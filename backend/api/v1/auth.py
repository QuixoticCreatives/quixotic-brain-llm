"""Authentication and accounts — PRD §5 (FR-AUTH-01..07).

Sign-in creates a server-side session sent as an HttpOnly cookie (FR-AUTH-06); suspension or rejection revokes it at once
(FR-AUTH-05). Self-registered accounts start Pending and can do nothing until an administrator approves them (FR-AUTH-03)."""
from __future__ import annotations

import base64
import io
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs
from typing import Optional
from uuid import UUID

import jwt
import segno
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import BackgroundTasks, APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from ...analytics import audit
from ...auth.security import (_DUMMY_HASH, LoginThrottle, UsedCodes, SlidingWindowLimiter, decrypt_secret, encrypt_secret, hash_password,
                              needs_rehash, new_totp_secret, password_problem, totp_uri, verify_password, verify_totp)
from ...learning.feedback import style_hints
from ...notifications.mail import reset_email, send_safely, verification_email
from ...permissions.access import Principal
from ...permissions.roles import ROLE_LABELS, Role, permissions_of
from ..deps import (apply_portal_admin, apply_portal_department, CSRF_COOKIE, SESSION_COOKIE, SessionInfo, current_principal, current_session, get_services,
                    mfa_required)
from ..services import Services
from .integrations import valid_signature

router = APIRouter(prefix="/v1/auth", tags=["auth"])
throttle = LoginThrottle()
# Security hardening 2026-11-14 (docs/PRD_GAPS.md): failures are also counted per client address, so one address cannot
# spray passwords over many accounts; and an accepted two-step code cannot be used a second time.
IP_LOGIN_MAX_FAILURES = 50
ip_throttle = LoginThrottle(max_failures=IP_LOGIN_MAX_FAILURES)
used_codes = UsedCodes()

# Messages for states other than Active (FR-AUTH-03/05). Shown only after the right password, so they reveal nothing.
STATE_MESSAGES = {
    "pending": "Your account is waiting for approval by an administrator. You can sign in once it is approved.",
    "rejected": "Your account request was not approved. Please contact your administrator.",
    "suspended": "Your account is suspended. Please contact your administrator.",
    "deactivated": "Your account is no longer active. Please contact your administrator.",
}


def _client(request: Request) -> tuple[str, str]:
    return (request.client.host if request.client else "unknown"), request.headers.get("user-agent", "")


def _set_session_cookies(response: Response, svc: Services, token: str, csrf: str, ttl: Optional[int] = None) -> None:
    secure, ttl = svc.settings.secure_cookies, ttl or svc.settings.session_ttl_seconds
    response.set_cookie(SESSION_COOKIE, token, max_age=ttl, httponly=True, secure=secure, samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, csrf, max_age=ttl, httponly=False, secure=secure, samesite="lax", path="/")


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


class LoginRequest(BaseModel):
    identifier: str = Field(max_length=200)        # email or username
    password: str = Field(max_length=200)


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, svc: Services = Depends(get_services)):
    ident = body.identifier.strip()
    ip, ua = _client(request)
    if throttle.blocked(ident) or ip_throttle.blocked(ip):
        raise HTTPException(429, "Too many failed attempts. Please wait 15 minutes and try again.")
    user = svc.users.get_by_login(ident)
    ok = verify_password(body.password, user["password_hash"] if user else _DUMMY_HASH)   # same work whether or not it exists
    if not user or not ok:
        throttle.failure(ident)
        ip_throttle.failure(ip)
        audit.record(svc.ops, audit.FAILED_AUTHENTICATION, None, ident)
        raise HTTPException(401, "invalid credentials")
    if user.get("portal_user_id"):                           # Portal people sign in through the Portal only (owner decision)
        throttle.failure(ident)
        audit.record(svc.ops, audit.FAILED_AUTHENTICATION, user["id"], user["employee_id"], reason="portal_only")
        raise HTTPException(401, "invalid credentials")
    state = user["account_status"]
    if state != "active":
        audit.record(svc.ops, audit.FAILED_AUTHENTICATION, user["id"], user["employee_id"], reason=state)
        detail = STATE_MESSAGES[state]
        if state == "pending" and not user.get("email_verified_at"):
            detail = "Please verify your email first: open the link we sent you. Then an administrator can approve your account."
        raise HTTPException(403, detail)
    throttle.success(ident)
    if needs_rehash(user["password_hash"]):                 # legacy scrypt -> Argon2id (FR-AUTH-06)
        svc.users.set_password_hash(user["id"], hash_password(body.password))
    needs_mfa = mfa_required(user, svc)
    token, csrf = svc.sessions.create(user["id"], svc.settings.session_ttl_seconds, mfa_passed=not needs_mfa, ip=ip, user_agent=ua)
    _set_session_cookies(response, svc, token, csrf)
    svc.users.record_login(user["id"])
    audit.record(svc.ops, audit.USER_LOGIN, user["id"], user["employee_id"])
    mfa = "none" if not needs_mfa else ("verify" if user.get("mfa_enabled_at") else "setup")
    return {"status": "ok", "mfa": mfa, "csrf_token": csrf}


# ---- Portal single sign-on (docs/PRD_GAPS.md "Portal SSO") ----
class _Refused(Exception):
    """Carries the real reason for the audit log; the caller only ever sees the same 401."""


def _refuse(svc: Services, reason: str, request: Request, user: Optional[dict] = None, sub: Optional[str] = None) -> HTTPException:
    audit.record(svc.ops, audit.FAILED_AUTHENTICATION, user["id"] if user else None,
                 user["employee_id"] if user else (f"portal:{sub}" if sub else None), reason=reason, via="portal",
                 ip=_client(request)[0])
    return HTTPException(401, "sign-in failed")                # one body for every refusal: nothing to learn from it


def _verify_portal_token(svc: Services, token: str) -> dict:
    s = svc.settings
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(s.portal_public_key))
        claims = jwt.decode(token, key, algorithms=["EdDSA"], audience="maqsad", issuer=s.portal_issuer, leeway=10,
                            options={"require": ["iss", "aud", "sub", "jti", "exp", "iat"]})
    except jwt.ExpiredSignatureError:
        raise _Refused("expired")
    except jwt.InvalidAudienceError:
        raise _Refused("aud")
    except jwt.InvalidIssuerError:
        raise _Refused("iss")
    except jwt.MissingRequiredClaimError:
        raise _Refused("claims")
    except jwt.PyJWTError:
        raise _Refused("bad_sig")
    sub, username, jti = str(claims["sub"]), str(claims.get("username") or "").strip(), str(claims["jti"])
    if not sub.isdigit() or len(sub) > 18 or not username or len(username) > 64 or any(c.isspace() for c in username) or not jti \
            or not all(isinstance(claims.get(k), str) and claims[k] for k in ("ip", "ua_hash")) \
            or not isinstance(claims["exp"], (int, float)) or not isinstance(claims["iat"], (int, float)) or claims["exp"] - claims["iat"] > 120:
        raise _Refused("claims")                               # a longer-lived token than the contract allows is not one of ours
    claims["_sub"], claims["_username"] = int(sub), username
    return claims


@router.post("/portal")
async def portal_login(request: Request, svc: Services = Depends(get_services)):
    if not svc.settings.portal_public_key:
        raise HTTPException(404, "not found")                  # feature off: the endpoint does not exist
    raw = await request.body()
    token = (parse_qs(raw.decode("utf-8", "replace")).get("token") or [""])[0]
    as_json = "application/json" in request.headers.get("accept", "")
    sub = None
    try:
        if as_json and not valid_signature(svc.settings.portal_hook_secret, request.headers.get("x-quixotic-timestamp"),
                                           request.headers.get("x-quixotic-signature"), raw):
            raise _Refused("bad_hmac")                         # only the Portal server may get a bearer token
        claims = _verify_portal_token(svc, token)
        sub = str(claims["_sub"])
        if not svc.users.use_jti(claims["jti"], claims["_sub"], int(claims["exp"] - time.time()) + 10 + 1):
            raise _Refused("replay")
        user, created = _portal_user(svc, claims)
        if user["account_status"] == "deactivated":
            if not user.get("deactivated_by_portal"):
                raise _Refused("state")                        # a Maqsad admin deactivated them: only a Maqsad admin undoes it
            svc.users.set_status(user["id"], "active", None, "portal: active again", expect={"deactivated"})
            audit.record(svc.ops, audit.PERMISSION_CHANGE, user["id"], user["employee_id"], action="portal_reactivated")
        elif user["account_status"] != "active":
            raise _Refused("state")                            # suspended / rejected / pending
        if not created:
            svc.users.sync_portal_profile(user["id"], " ".join(str(claims.get("name") or user["full_name"]).split())[:80] or user["full_name"],
                                          _email(claims), claims["_username"])
        # Owner rule: Portal Admin = Maqsad admin. Only a boolean `true` counts; a missing or any other claim is not admin.
        apply_portal_admin(svc, user, claims.get("portal_admin") is True)
        apply_portal_department(svc, user, claims.get("portal_department"))   # owner 2026-12-25: answers follow the department
        user = svc.users.get(user["id"])
    except _Refused as e:
        raise _refuse(svc, str(e), request, sub=sub)
    needs_mfa = mfa_required(user, svc)
    ip, ua = _client(request)
    ttl = svc.settings.portal_session_ttl_seconds
    ua_hash = claims.get("ua_hash") if isinstance(claims.get("ua_hash"), str) else ""
    bound = dict(bound_ip=str(claims.get("ip") or ""), bound_ua_hash=ua_hash, kind="portal")
    if as_json:
        bound = dict(kind="portal_server")                     # never leaves the Portal server, which enforces office-only itself
    # The Portal ran its own two-step in this Portal session: only a JSON `true` counts (owner decision 2026-11-05).
    portal_mfa = claims.get("portal_mfa") is True
    token_, csrf = svc.sessions.create(user["id"], ttl, mfa_passed=(not needs_mfa) or portal_mfa, ip=ip, user_agent=ua, **bound)
    svc.users.record_login(user["id"])
    audit.record(svc.ops, audit.USER_LOGIN, user["id"], user["employee_id"], via="portal", portal_mfa=portal_mfa)
    mfa = "none" if not needs_mfa or portal_mfa else ("verify" if user.get("mfa_enabled_at") else "setup")
    if as_json:
        return {"token": token_, "csrf_token": csrf, "mfa": mfa,
                "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()}
    response = RedirectResponse("/", status_code=303)
    _set_session_cookies(response, svc, token_, csrf, ttl)
    return response


def _email(claims: dict) -> Optional[str]:
    e = str(claims.get("email") or "").strip().lower()
    return e if EMAIL_RE.match(e) else None


def _portal_user(svc: Services, claims: dict) -> tuple[dict, bool]:
    """Find, link or create the Maqsad user for this Portal user. (user, created). Fails closed on any clash."""
    pid, username, email = claims["_sub"], claims["_username"], _email(claims)
    user = svc.users.get_by_portal_id(pid)
    if user:
        return user, False
    other = svc.users.get_by_email(email) if email else None
    if other:                                                  # owner decision: an existing account with the same email is linked
        if other.get("portal_user_id"):
            raise _Refused("clash")
        if other["role"] != "employee" or other.get("mfa_enabled_at"):
            raise _Refused("link_refused")                     # never hand a privileged account to whoever controls a Portal email
        if not svc.users.link_portal(other["id"], pid):
            raise _Refused("clash")
        svc.sessions.revoke_user(other["id"])                  # whoever held this account before must sign in again, via the Portal
        svc.ops.revoke_user_api_keys(other["id"])
        audit.record(svc.ops, audit.PERMISSION_CHANGE, other["id"], other["employee_id"], action="portal_linked", portal_user_id=pid)
        return svc.users.get(other["id"]), False
    if svc.users.username_or_email_taken(username, email or f"portal-{pid}@portal.invalid"):
        raise _Refused("clash")                                # same username, different unlinked person: never merge silently
    free_email = email if email else f"portal-{pid}@portal.invalid"
    uid = svc.users.create_portal_user(pid, username, free_email, " ".join(str(claims.get("name") or username).split())[:80],
                                       hash_password(secrets.token_urlsafe(48)))
    if uid is None:
        raise _Refused("clash")
    audit.record(svc.ops, audit.PERMISSION_CHANGE, uid, username, action="portal_user_created", portal_user_id=pid)
    return svc.users.get(uid), True


@router.post("/logout")
def logout(response: Response, info: SessionInfo = Depends(current_session), svc: Services = Depends(get_services)):
    svc.sessions.revoke(info.session["id"])
    _clear_session_cookies(response)
    return {"status": "signed_out"}


# ---- admin MFA (FR-AUTH-06): TOTP from an authenticator app ----
class MfaCode(BaseModel):
    code: str = Field(max_length=12)


def _mfa_key(svc: Services) -> str:
    return svc.settings.field_encryption_key


@router.post("/mfa/setup")                         # 2026-11-14: was GET; it changes state
def mfa_setup(info: SessionInfo = Depends(current_session), svc: Services = Depends(get_services)):
    """A new secret to add to an authenticator app. Not available once MFA is on (resetting it is an admin action)."""
    user = info.user
    if user.get("mfa_enabled_at"):
        raise HTTPException(409, "two-step sign-in is already set up")
    secret = new_totp_secret()
    svc.users.set_mfa(user["id"], encrypt_secret(secret, _mfa_key(svc)), enabled=False)
    uri = totp_uri(secret, user["email"])
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=5, border=2)
    return {"secret": secret, "otpauth_uri": uri,
            "qr_svg": "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()}


def _check_code(info: SessionInfo, svc: Services, code: str, secret_enc: Optional[str]) -> None:
    key = f"mfa:{info.user['id']}"
    if throttle.blocked(key):
        raise HTTPException(429, "Too many wrong codes. Please wait 15 minutes and try again.")
    secret = decrypt_secret(secret_enc or "", _mfa_key(svc))
    if not secret or not verify_totp(secret, code) or not used_codes.first_use(info.user["id"], code):
        throttle.failure(key)
        audit.record(svc.ops, audit.FAILED_AUTHENTICATION, info.user["id"], info.user["employee_id"], reason="mfa")
        raise HTTPException(401, "That code is not correct, or it was already used. Wait for the next code in your app and try again.")
    throttle.success(key)
    svc.sessions.mark_mfa_passed(info.session["id"])
    if info.session.get("kind") == "portal":              # the chat panel's server session is the same person: no second prompt
        svc.sessions.mark_portal_server_mfa_passed(info.user["id"])


@router.post("/mfa/enable")
def mfa_enable(body: MfaCode, info: SessionInfo = Depends(current_session), svc: Services = Depends(get_services)):
    user = svc.users.get(info.user["id"])                 # the secret was saved by /mfa/setup in this session
    if user.get("mfa_enabled_at"):
        raise HTTPException(409, "two-step sign-in is already set up")
    _check_code(info, svc, body.code, user.get("mfa_secret_enc"))
    svc.users.set_mfa(user["id"], user["mfa_secret_enc"], enabled=True)
    svc.sessions.revoke_user(user["id"], except_session=info.session["id"])   # 2026-11-14: other devices sign in again
    audit.record(svc.ops, audit.ADMIN_ACTION, user["id"], user["employee_id"], action="mfa_enabled")
    return {"mfa": "passed"}


@router.post("/mfa/verify")
def mfa_verify(body: MfaCode, info: SessionInfo = Depends(current_session), svc: Services = Depends(get_services)):
    if not info.user.get("mfa_enabled_at"):
        raise HTTPException(409, "two-step sign-in is not set up yet")
    _check_code(info, svc, body.code, info.user.get("mfa_secret_enc"))
    return {"mfa": "passed"}


# ---- self sign-up (FR-AUTH-01): the person picks a username and password; an administrator approves (FR-AUTH-04) ----
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,29}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9 ()-]{7,20}$")
signup_limiter = SlidingWindowLimiter(window_seconds=3600)       # accounts actually requested
attempt_limiter = SlidingWindowLimiter(window_seconds=3600)      # every try, so usernames cannot be probed without limit
mail_limiter = SlidingWindowLimiter(window_seconds=3600)         # verification / reset emails per address
SIGNUPS_PER_HOUR, ATTEMPTS_PER_HOUR, MAILS_PER_HOUR = 5, 30, 5   # implementation necessity against abuse (docs/PRD_GAPS.md)


class Registration(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    username: str = Field(min_length=3, max_length=30)
    email: str = Field(max_length=120)
    password: str = Field(min_length=8, max_length=200)
    department_id: UUID                          # FR-AUTH-01 "requested department" (required)
    phone: Optional[str] = Field(default=None, max_length=30)      # FR-AUTH-01 optional


@router.get("/signup-options")
def signup_options(svc: Services = Depends(get_services)):
    """Public: department names for the sign-up form (names only, no people, no knowledge)."""
    return {"departments": [{"id": str(d["id"]), "name": d["name"]} for d in svc.users.list_departments(include_archived=False)]}


def _send_verification(svc: Services, user_id: UUID, name: str, email: str, background: Optional[BackgroundTasks] = None) -> None:
    token = svc.one_time.issue(user_id, "verify_email", svc.settings.one_time_link_ttl_seconds)
    args = (svc.mailer, email, *verification_email(name, f"{svc.settings.public_url}/#/verify?token={token}"))
    if background is not None:                          # 2026-11-14: after the response (no timing hint about accounts)
        background.add_task(send_safely, *args)
    else:
        send_safely(*args)


@router.post("/register", status_code=201)
def register(body: Registration, request: Request, svc: Services = Depends(get_services)):
    ip, _ = _client(request)
    if not attempt_limiter.allow(ip, ATTEMPTS_PER_HOUR):
        raise HTTPException(429, "Too many sign-up requests. Please try again later.")
    username, email = body.username.strip().lower(), body.email.strip().lower()
    name = " ".join(body.full_name.split())
    phone = " ".join((body.phone or "").split()) or None
    if not USERNAME_RE.match(username):
        raise HTTPException(422, "The username must be 3-30 characters: lowercase letters, numbers, dot, dash or underscore.")
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    if len(name) < 2:
        raise HTTPException(422, "Enter your full name.")
    if phone and not PHONE_RE.match(phone):
        raise HTTPException(422, "Enter a valid phone number or leave it empty.")
    problem = password_problem(body.password, username, email.split("@")[0], name)
    if problem:
        raise HTTPException(422, problem)
    if body.department_id not in svc.users.all_department_ids():
        raise HTTPException(422, "Choose the department you work in.")
    if svc.users.username_or_email_taken(username, email):
        raise HTTPException(409, "That username or email is already taken. Choose another, or sign in if it is yours.")
    if not signup_limiter.allow(ip, SIGNUPS_PER_HOUR):
        raise HTTPException(429, "Too many accounts were requested from this address. Please try again later.")
    uid = svc.users.create_pending_user(username, email, name, hash_password(body.password), body.department_id, phone)
    audit.record(svc.ops, audit.PERMISSION_CHANGE, uid, username, action="signup_requested")
    _send_verification(svc, uid, name, email)
    return {"status": "pending", "email_verification": "sent"}


class TokenBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@router.post("/verify-email")
def verify_email(body: TokenBody, svc: Services = Depends(get_services)):
    uid = svc.one_time.consume(body.token, "verify_email")
    if uid is None:
        raise HTTPException(400, "This link is not valid any more. Ask for a new one from the sign-in page.")
    svc.users.mark_email_verified(uid)
    user = svc.users.get(uid)
    audit.record(svc.ops, audit.ADMIN_ACTION, uid, user["employee_id"], action="email_verified")
    return {"verified": True, "account_status": user["account_status"]}


class EmailBody(BaseModel):
    identifier: str = Field(max_length=200)        # email or username


@router.post("/verify-email/resend", status_code=202)
def resend_verification(body: EmailBody, request: Request, background: BackgroundTasks, svc: Services = Depends(get_services)):
    """Always 202, so it never reveals whether an account exists (PRD §10 account enumeration)."""
    ip, _ = _client(request)
    user = svc.users.get_by_login(body.identifier.strip())
    if user and not user.get("email_verified_at") and mail_limiter.allow(f"{ip}:{user['id']}", MAILS_PER_HOUR):
        _send_verification(svc, user["id"], user["full_name"], user["email"], background)
    return {"status": "if the account exists and is not verified, a new link was sent"}


@router.post("/password-reset", status_code=202)
def password_reset_request(body: EmailBody, request: Request, background: BackgroundTasks, svc: Services = Depends(get_services)):
    """FR-AUTH-06 password reset. Always 202 (no account enumeration). Only Active accounts get a link."""
    ip, _ = _client(request)
    user = svc.users.get_by_login(body.identifier.strip())
    if user and user["account_status"] == "active" and not user.get("portal_user_id") and mail_limiter.allow(f"{ip}:{user['id']}", MAILS_PER_HOUR):
        token = svc.one_time.issue(user["id"], "reset_password", svc.settings.one_time_link_ttl_seconds)
        # 2026-11-14: sent after the response, so response time does not reveal which accounts exist (PRD §10)
        background.add_task(send_safely, svc.mailer, user["email"], *reset_email(user["full_name"], f"{svc.settings.public_url}/#/reset?token={token}"))
    return {"status": "if the account exists, a reset link was sent"}


class ResetConfirm(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/password-reset/confirm")
def password_reset_confirm(body: ResetConfirm, svc: Services = Depends(get_services)):
    uid = svc.one_time.consume(body.token, "reset_password")
    user = svc.users.get(uid) if uid else None
    if not user or user["account_status"] != "active" or user.get("portal_user_id"):
        raise HTTPException(400, "This link is not valid any more. Ask for a new one.")
    problem = password_problem(body.new_password, user["employee_id"], user["email"].split("@")[0], user["full_name"])
    if problem:
        raise HTTPException(422, problem)
    svc.users.set_password_hash(uid, hash_password(body.new_password))
    svc.sessions.revoke_user(uid)                       # every device signs in again with the new password
    audit.record(svc.ops, audit.ADMIN_ACTION, uid, user["employee_id"], action="password_reset")
    return {"changed": True}


STYLES = ("concise", "balanced", "detailed")
TONES = ("professional", "friendly", "direct")
LANGUAGES = ("auto", "english", "urdu", "roman_urdu")
AVATAR_PREFIXES = ("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")
MAX_AVATAR_CHARS = 300_000          # a 256 px photo is ~30-60 KB; bounds what one profile can store


def clean_preferences(raw: dict | None) -> dict:
    """Only known keys with known values; free text is trimmed and length-limited. Used when saving AND when reading, so a
    hand-edited row can never put anything else into a prompt."""
    raw = raw or {}
    pick = lambda key, allowed, default: raw.get(key) if raw.get(key) in allowed else default
    text = lambda key, n: " ".join(str(raw.get(key) or "").split())[:n]
    return {"answer_style": pick("answer_style", STYLES, "balanced"), "tone": pick("tone", TONES, "professional"),
            "language": pick("language", LANGUAGES, "auto"), "about_me": text("about_me", 500), "instructions": text("instructions", 500),
            "learn": raw.get("learn") is not False,                     # learn from my 👍/👎 (default on)
            "discord_slang": raw.get("discord_slang") is True}         # owner 2026-10-24: Discord Slang Mode (default off)


class ProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=80)
    avatar: Optional[str] = None            # data URL of a png / jpeg / webp image; "" removes the picture


class PreferencesUpdate(BaseModel):
    answer_style: str = "balanced"
    tone: str = "professional"
    language: str = "auto"
    about_me: str = Field(default="", max_length=500)
    instructions: str = Field(default="", max_length=500)
    learn: bool = True
    discord_slang: bool = False              # owner 2026-10-24: Discord Slang Mode


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


from .translate import can_translate  # noqa: E402


def _me(p: Principal, svc: Services) -> dict:
    """PRD §5 FR-AUTH-07: name, department(s), effective access scope and account settings."""
    user = svc.users.get(p.user_id)
    depts = {d["id"]: d for d in svc.users.list_departments()}
    active = {d for d, row in depts.items() if row["status"] == "active"}
    scope = active if p.all_departments else (p.department_ids & active)
    return {"user_id": str(p.user_id), "employee_id": p.employee_id, "role": p.role.value, "role_label": ROLE_LABELS[p.role],
            "permissions": permissions_of(p.role), "can_publish": p.can_publish,
            "can_translate": can_translate(p, svc),
            "account_status": user["account_status"], "email_verified": bool(user.get("email_verified_at")),
            "mfa_enabled": bool(user.get("mfa_enabled_at")),
            "full_name": user["full_name"], "email": user["email"], "phone": user.get("phone"), "avatar": user.get("avatar"),
            "preferences": clean_preferences(user.get("preferences")),
            "department_ids": [str(d) for d in p.department_ids],
            "departments": [{"id": str(d), "name": depts[d]["name"]} for d in p.department_ids if d in depts],
            # §6 FR-CHAT-06 / §4.2: the scopes this person may search; "Company Wide" only when it is really all of them
            "scope": [{"id": str(d), "name": depts[d]["name"]} for d in sorted(scope, key=lambda x: depts[x]["name"])],
            "company_wide": bool(active) and scope == active,
            "reviews_department_ids": [str(d) for d in p.managed_department_ids]}


@router.get("/me")
def me(p: Principal = Depends(current_principal), svc: Services = Depends(get_services)):
    return _me(p, svc)


@router.get("/session")
def session_state(info: SessionInfo = Depends(current_session), svc: Services = Depends(get_services)):
    """What the app must show before the main screen: nothing, or the two-step sign-in (setup or code)."""
    need = mfa_required(info.user, svc) and not info.session["mfa_passed"]
    return {"mfa": "none" if not need else ("verify" if info.user.get("mfa_enabled_at") else "setup"),
            "full_name": info.user["full_name"], "email": info.user["email"]}


@router.get("/status-history")
def my_status_history(p: Principal = Depends(current_principal), svc: Services = Depends(get_services)):
    """FR-AUTH-07 / §3 Employee: "view own account status"."""
    return {"history": [{**h, "actor": h["actor"]} for h in svc.users.status_history(p.user_id)]}


@router.patch("/profile")
def update_profile(body: ProfileUpdate, p: Principal = Depends(current_principal), svc: Services = Depends(get_services)):
    name = " ".join(body.full_name.split()) if body.full_name is not None else None
    if name is not None and not name:
        raise HTTPException(422, "name cannot be empty")
    avatar, clear = None, False
    if body.avatar == "":
        clear = True
    elif body.avatar is not None:
        if not body.avatar.startswith(AVATAR_PREFIXES) or len(body.avatar) > MAX_AVATAR_CHARS:
            raise HTTPException(422, "the picture must be a PNG, JPEG or WebP image under about 200 KB")
        try:
            base64.b64decode(body.avatar.split(",", 1)[1], validate=True)
        except Exception:
            raise HTTPException(422, "the picture could not be read")
        avatar = body.avatar
    svc.users.update_profile(p.user_id, name, avatar, clear)
    return _me(p, svc)


@router.put("/preferences")
def save_preferences(body: PreferencesUpdate, p: Principal = Depends(current_principal), svc: Services = Depends(get_services)):
    prefs = clean_preferences(body.model_dump())
    svc.users.set_preferences(p.user_id, prefs)
    return prefs


def learned_hints(svc, user_id, user=None) -> list[str]:
    """Style patterns found in this person's own ratings (backend/learning/feedback.py). Empty when learning is off or too few ratings."""
    if not getattr(svc.settings, "feedback_learning", False) or not hasattr(svc.ops, "rated_answers"):
        return []
    user = user or svc.users.get(user_id) or {}
    since = max([t for t in (user.get("learning_reset_at"), svc.ops.learning_since()) if t], default=None)
    return style_hints(svc.ops.rated_answers(user_id, since))


@router.get("/learned")
def learned(p: Principal = Depends(current_principal), svc: Services = Depends(get_services)):
    user = svc.users.get(p.user_id) or {}
    since = max([t for t in (user.get("learning_reset_at"), svc.ops.learning_since()) if t], default=None)
    rated = svc.ops.rated_answers(p.user_id, since)
    return {"enabled": bool(svc.settings.feedback_learning and clean_preferences(user.get("preferences"))["learn"]),
            "hints": style_hints(rated), "liked": sum(r["helpful"] for r in rated), "disliked": sum(not r["helpful"] for r in rated)}


@router.post("/learned/reset")
def forget_learned(p: Principal = Depends(current_principal), svc: Services = Depends(get_services)):
    svc.ops.reset_user_learning(p.user_id)
    return {"reset": True}


@router.post("/password")
def change_password(body: PasswordChange, p: Principal = Depends(current_principal), info: SessionInfo = Depends(current_session),
                    svc: Services = Depends(get_services)):
    key = f"pw:{p.user_id}"
    if throttle.blocked(key):
        raise HTTPException(429, "Too many failed attempts. Please wait 15 minutes and try again.")
    user = svc.users.get(p.user_id)
    if not verify_password(body.current_password, user["password_hash"]):
        throttle.failure(key)
        raise HTTPException(403, "Your current password is not correct.")
    if body.new_password == body.current_password:
        raise HTTPException(422, "Choose a password different from the current one.")
    problem = password_problem(body.new_password, user["employee_id"], user["email"].split("@")[0], user["full_name"])
    if problem:
        raise HTTPException(422, problem)
    throttle.success(key)
    svc.users.set_password_hash(p.user_id, hash_password(body.new_password))
    svc.sessions.revoke_user(p.user_id, except_session=info.session["id"])      # other devices sign in again
    audit.record(svc.ops, audit.ADMIN_ACTION, p.user_id, p.employee_id, action="password_changed")
    return {"changed": True}
