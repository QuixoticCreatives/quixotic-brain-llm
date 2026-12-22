# PRD gaps and implementation necessities
History: git log -p docs/PRD_GAPS.md
Rule (`CLAUDE.md`): PRD is the only truth. Where silent, code requires an explicit setting/plug-in or does the smallest thing, listed here. ❓ = owner decision open (stated behaviour applies meanwhile). "veto" = owner may reject. Citations in code/older text may refer to the superseded PRD (`docs/archive/PRODUCT_quixotic_brain_v0.md`); new work cites the current PRD.

## 0. Current behaviour and decisions

### Accounts, auth, roles (M1–M2)
- Five account states (§5 FR-AUTH-05) in `users.account_status`; history in `account_status_history`; leaving Active revokes all sessions.
- Email verification required before approval; `QB_MAIL_BACKEND` = `smtp`|`console`. ❓ production SMTP service + sender.
- Argon2id (old scrypt rehashed on login). Server-side sessions, HttpOnly `qb_session` cookie, CSRF, `QB_SESSION_TTL_SECONDS`, `POST /v1/auth/logout`. Password reset: one-time link (`QB_ONE_TIME_LINK_TTL_SECONDS`), always 202.
- Admin MFA = TOTP (veto): required for Knowledge Admin, System Admin, Founder/CEO when `QB_ADMIN_MFA_REQUIRED=true` (keep true in prod); secret encrypted with `QB_FIELD_ENCRYPTION_KEY`.
- First admin: `python -m backend.cli bootstrap-admin` (refuses if a System Admin exists).
- Signup: full name, username, work email, password+confirm, requested department (required), optional phone; role always Employee.
- Roles (veto): contributor->employee, manager->department_reviewer, administrator->system_admin; plus `knowledge_admin` (publishes only with `can_publish`), `founder_ceo`. Page access per §7 page (`backend/permissions/roles.py`). Knowledge Admin, System Admin, Founder/CEO search all departments. ❓ confirm Founder/CEO pages.
- "Company Wide" never implicit (§4.2, §15).
- ❓ Self-approval: managers can approve own uploads; which changes need separation of duties?

### Knowledge, retrieval, answers
- Statuses Draft/Under Review/Approved/Published/Archived. ❓ old `rejected`/`expired` mapped to Archived; keep as change outcomes?
- Retrieval: Published, effective date reached, not expired.
- LLM: OpenAI now; DeepSeek later via `QB_GENERATION_PROVIDER=deepseek`, `DEEPSEEK_API_KEY` (`https://api.deepseek.com`, `openai` SDK). Keys only in Secrets Manager/server env (§10). Model ids required.
- Not-found: exactly "I couldn't find an approved answer in the company knowledge base." + Report missing information (internal word `NO_APPROVED_ANSWER`).
- Knowledge gaps: `knowledge_gaps`, `knowledge_gap_reports`; routing (veto): question's department, else asker's only dept, else unassigned; reviewers emailed; admins see counts/comments, never askers. ❓ de-dup = exact normalized text.
- Past sales chats OFF: `QB_SALES_HISTORY_ENABLED=false` gates all use. Optional history-only answers need `QB_SALES_HISTORY_MIN_SIMILARITY` (placeholder 0.55) and are labelled "Based on past sales chats, not an official Quixotic policy. No approved policy or SOP covers this yet." (rule 14; logged as failed question).
- Confidence label kept in UI (not PRD-required). ❓ keep or remove?
- Answer in question's language (prompt rule 8, §6 FR-CHAT-08).
- Web Search pill and microphone shown but disabled until P1. ❓ OK?

### Knowledge model (M3)
- Every change is a `knowledge_proposals` row with `approval_decisions`; metadata applies only at publication; reject/changes needs a note -> Draft.
- Who decides (veto): Department Reviewer for own departments; Knowledge Admin only with publisher grant; System Admin/Founder/CEO everywhere; publication needs >=1 publisher decision. ❓ approval matrix per department (§3).
- High impact (HR, pay/payroll/salary, discount, refund, customer payment, security) needs two different approvers (§9 step 5), applied everywhere; text detection can raise, never lower.
- Publication (worker): index -> write note to Git vault + commit -> switch version in one DB transaction -> verify retrieval -> on failure restore previous, email System Admins; admins can retry. `still_eligible()` rechecks at answer time.
- ❓ Sensitivity levels: required `QB_SENSITIVITY_LEVELS_JSON` (level -> roles; `.env.example` proposes internal/confidential/restricted). Pre-M3 docs are `unclassified` and not retrievable until classified (Documents -> "Classify now").
- Vault: Git at `QB_VAULT_DIR`; folder = first department (`Sales/Fresh-Seller/`); archived -> `Archive/`; one commit per publication. ❓ Front-matter keys (veto): `id, title, category, departments, sensitivity, owner, approved_by, source, effective_date, expires, version, status, checksum, updated`. Needs `git` on server.
- Obsidian import: `.md` or `.zip` (skips `.obsidian/`, `Archive/`); each note a proposal; re-import ignored.
- Uploads PDF/DOCX/TXT/MD; only never-published docs deletable, else archived.
- Dashboard/Insights/System figures aggregate only; "potential duplicates"/"conflicting policies" empty (no PRD rule). System has incident switch (pauses answers), read-only RAG settings, audited audit-log CSV export.
- ❓ Production sizing: laptop answer p95 15 s, search p95 4 s vs §2 targets 8 s/2 s; run AT-09.

### Departments (owner)
Company General, HR, Sales - Fresh Seller, Sales - Upseller, Production, Marketing, Customer Support, Leadership, Training via `python -m backend.cli seed-departments`. No hierarchy; Glossary/Archive are vault folders. ❓ clear old pre-M3 knowledge rows (irreversible) or keep?

### Owner-approved additions (not in the PRD)
- **Discord Slang Mode** (owner, 2026-10-24): per-user setting in Personalization, default off (`preferences.discord_slang`); when on, every AI-written message (answers, client messages, translations) is short, lowercase Discord-style slang matching the client's vibe; context, sales rules and company facts unchanged; verbosity low. Chat shows a 'Discord slang' chip with X to turn it off.
- **Images** (owner, 2026-10-24): paste (Ctrl+V), drop or attach up to 4 images per question (browser shrinks to 2048 px JPEG; server accepts PNG/JPEG/WEBP/GIF up to 8 MB each); sent to the answer model with the question, never stored (chat keeps '[N image(s) attached]'); text in images is data. **Create image**: mode or 'generate/create an image…' / 'tasveer banao'; `POST /v1/images`, `QB_IMAGE_MODEL=gpt-image-1-mini` (gpt-image-1 not available on this account), `QB_IMAGE_QUALITY`; optional reference images; result returned to the browser, not stored; audit `image_generation` (prompt length only).
- **Image QA upgrade** (owner request 2026-10-25 "make it according to the world best AI"; QA audit): images sent at `detail: high`; follow-ups resend the chat's last image from the browser for 3 messages (`images_earlier`, nothing stored); `[unclear]` for unreadable text; Image 1/2 numbering; screenshot replies start with 'What they're asking'; client messages never promise mockups, delivery times or revision counts; '(worked in past chats)' removed in code unless a closed past chat was retrieved. Image creation: art director returns an asset type, edit flag, fan-art flag and exact text; edits keep the source's size and background (gpt-image-1-mini rejects `input_fidelity`, measured); transparent stickers/emotes touching the frame are redrawn once, then padded; Twitch/YouTube banners and screens are cropped to the platform's exact size; emotes and badges get 112/56/28 and 72/36/18 px files (Discord emote 128); caption built from the measured output in the user's language; fan-art warning for existing characters; 'Final quality' button = quality `high`. Choices made here (sizes from the platforms' published specs, 4% edge margin, 3 follow-up messages) are owner-vetoable. Not done: several variations per request, OCR check of the lettering, brand/style memory, vector export, gallery.
- **Composer and client tone** (owner 2026-10-25): Slang Mode is a quick toggle in the composer (same saved per-user setting as Personalization); Web Search moved into the Company Knowledge menu ('+ Web' on the pill, chip with ✕ while on). Create image mode with a picture attached sends `prefer_image` to /v1/ask and the model decides: draw (CREATE_IMAGE) or read / reply. A pasted message that reads like a client's is treated as client communication (always in scope): reply options in the client's language and script, mirroring their tone (formal, funny, slang; flirty/'romantic' = warm and playful but professional, never flirting back), aimed at selling the artwork without pressure.
- **Web Search toggle** (owner, 2026-10-24; PRD §14 had it as governed P1): off until the user switches it on in the chat; then OpenAI's built-in web_search answers any question (office-only scope lifted for that question) with source links. Quixotic's own facts still only from approved knowledge; web pages are data. `QB_WEB_SEARCH_ENABLED`; logged with confidence `web` (migration 016).
- **Answer model gpt-5-mini** (owner, 2026-10-21; was gpt-5-nano): measured on the same 3-turn chat, nano skipped follow-up questions and wrote client messages in Roman Urdu at times (37-157 s); mini followed the format every turn in 6-23 s.
- **Follow-up questions + 3 options** (owner, 2026-10-21): unclear client situations get 2-3 short questions first (once per situation), then 3 options modelled on closed past chats.
- **General assistant** (owner, 2026-10-21, `QB_GENERAL_ASSISTANT=true`): answers like a basic ChatGPT but for office work only (client replies, sales, policies/SOPs, work writing, translation, design work); greetings get one line; anything else gets a fixed polite "office work only" reply (`OFF_TOPIC`). Approved policies (permission-filtered as before) and similar past chats are passed as context; weak matches are left out. Overrides §6 FR-CHAT-04's fixed refusal. Kept: company facts (prices, discounts, refunds, deadlines, rules) only from approved knowledge; a missing one is said plainly and becomes a knowledge gap (`MISSING_COMPANY_INFO`). UI tag "General AI answer".
- **Office assistant mode** (owner, 2026-10-21): approved knowledge (department policies) = primary source; past sales chats = secondary (`QB_SALES_HISTORY_ENABLED=true`, examples of how people handled a situation, never policy). Every suggested client reply follows the owner's selling boundaries (trust, authenticity, not greedy, client satisfaction first; prompt rule 15) and is given in client-ready English with a short why in the user's language (rule 16). "What should I reply?" with no policy and no matching past chat: `QB_GENERAL_GUIDANCE=true` gives advice labelled "General guidance, not company policy", rejected by code if it contains a price, amount, %, discount or time promise; still logged as a gap. Other questions without evidence keep the exact §6 FR-CHAT-04 reply.
- **Translate for client for everyone** (owner, 2026-10-21): `QB_TRANSLATE_DEPARTMENTS=all`.
- Visibility check `_may_see` now also requires the access level (§8); before, department alone decided (found in this audit).
- **Translate for client** (owner, 2026-10-20): upsellers and fresh sellers write a client message in Urdu / Roman Urdu and get polite, client-ready English (`POST /v1/translate`; chat Answer mode "Translate for client"). Who gets it: members of `QB_TRANSLATE_DEPARTMENTS` (comma-separated names; unset = off), checked on the server. It uses the configured answer model with `TRANSLATE_PROMPT` (keep every number, price and date; add no prices, discounts or promises; the text is data). No company documents are used. The message is not stored: there is no chat history and no query log, and the audit entry `translation` records only the length. Limit: 2,000 characters. ❓ Should admins and reviewers also get it?
- **Task routing and quality fixes V2** (owner 2026-10-26 "CRITICAL QUALITY FIXES V2"; not in the PRD): every general chat message is first classified by one low-effort call of the answer model (`classify_task`, `backend/generation/tasks.py`) into translation / artwork_ideas (concept explanations included) / greeting / feedback_explain / feedback_summary / client_reply / image / knowledge / casual / other, with count, length, artwork type, target language and whether it builds on the previous answer. Only the active task's rules are added before the question (priority: safety > selected mode > ACTIVE TASK > latest instruction > context > preferences > examples); a classifier failure falls back to the old single prompt. Choices made here (owner-vetoable): a requested 'line' = 12-19 words (5-6 lines = 60-114 words); a length or paragraph miss (outside 0.8x min .. 1.25x max + 5 words, extra paragraphs, wrong message count) gets ONE corrected rewrite; verbosity per task. Translation mode defaults to 'English ↔ Roman Urdu' (auto: English -> Roman Urdu, Roman Urdu/Urdu -> English, mixed = the model picks the dominant language); asking for the language the text is already in flips the direction; a copy or a still-wrong-language output is retried once with the reason and otherwise refused (error), never returned. 'Generate an image of this' passes the previous answer to the art director as `<approved_concept>` (data). New image asset `console_skin`: the caption says it is a mockup and the print file needs the exact console model and edition. Live regression suite `evaluation/quality_v2` (27 cases, fixed checks + an LLM judge on the configured OpenAI key, results saved per run); pytest `tests/test_task_routing.py` covers the deterministic parts.
- **Client Brain S1: client memory store** (owner spec 2026-10-29 `QUIXOTIC_CLIENT_BRAIN_UPGRADE_SPEC.md`, decisions in docs/CLIENT_BRAIN_GAP_ANALYSIS.md; not in the PRD §12): tables `clients`, `client_memories`, `client_memory_events` (migration 017), `backend/client_memory/rules.py`, `backend/database/client_memory.py`. Choices made here (owner-vetoable): visibility is department-wide plus administrators (owner did not choose; the spec's default); a client's Discord handle is unique per department, display names are not (alias collisions stay separate clients); there is no order table, so `order_ref` is the employee's order label (NULL = the client in general); budget and deadline hold one current value per order and a newer confirmed/observed value supersedes the older one for that order only, other categories add up unless the new fact names the one it corrects; a tentative fact never supersedes; guessed income, class, wealth or personality is refused by a word list (`_GUESSED_TRAIT`); deletion blanks the content and keeps the row and an event without content; events are append-only (database trigger). S2 API `/v1/clients` (create / find clients, current facts per order, history with events, add / confirm / delete a fact) for anyone with the Ask permission, scoped to their departments (all-department roles see all); another department's client answers 404. Changes are audited in `client_memory_events` (actor + time) rather than `audit_logs`, whose event list is fixed by PRD §53. No UI yet (slice S6).
- **Per-user AI request limit** (security audit 2026-11-14, F1; PRD silent): signed-in users share one budget for the paid model calls `/v1/ask`, `/v1/translate` (`/v1/images` removed 2026-11-14), default 20 per minute (`QB_USER_AI_REQUESTS_PER_MINUTE`, 0 = off), 429 with Retry-After 60. Per process (the existing `SlidingWindowLimiter`); API keys keep their per-key limit. Owner-vetoable.
- **Image creation removed** (owner 2026-11-14: "remove the image generate mode from this system and image icon"): `POST /v1/images`, the Create image mode, the art director, image post-processing and the composer's Attach image button are gone; a chat request for a picture (router task `image`, or a stray `CREATE_IMAGE` line) gets the fixed reply `IMAGES_OFF_TEXT` without a model call. Reading pasted or dropped screenshots stays (Ctrl+V / drag and drop; PNG/JPEG/WEBP/GIF, 8 MB, never stored). `QB_IMAGE_MODEL` and `QB_IMAGE_QUALITY` are ignored if still set. `pillow` (`requirements-images.txt`) is now unused; left in the image to keep the deploy unchanged (owner may remove). The entries above about Create image describe the removed feature.
- **Auth hardening** (owner 2026-11-14 "add some security features"; checklist audit, PRD §5 FR-AUTH-06 / §10 silent on numbers; owner-vetoable): login failures also counted per client address (50 per 15 min, `IP_LOGIN_MAX_FAILURES`) besides per account (10); an accepted two-step code cannot be reused (90 s, per process); enabling two-step sign-in signs out the user's other sessions; `/v1/auth/mfa/setup` is POST (CSRF-checked) instead of GET; reset and verification emails are sent after the response (no timing hint about which accounts exist); start-up refuses `change-me` placeholder secrets, and with an https `public_url` refuses `mail_backend=console` and `admin_mfa_required=false`; throttle memory no longer grows with every name tried; `Content-Security-Policy` on every response (`backend/main.py` `CSP`: own scripts only, Google Fonts, data:/blob: images, `frame-ancestors 'none'`). Not done (follow-ups): session token rotation after the two-step code (Bearer clients would lose their token), shared (Redis) limits across processes, a breached-password check, sign-up `409` still says a name is taken (limited to 30 tries per address per hour).

### Platform, API, UI
- API: `/v1/auth/*`, `/v1/admin/*`, `/v1/knowledge/*`, `/v1/chats` (+`/messages`), `/v1/ask`, `/v1/conversations` kept. Chat search covers own titles/messages only.
- Frontend `web/` (React 18, Vite 6.3, Tailwind 4.1, TS 5.8; Node 24 in Dockerfile), served via `QB_FRONTEND_DIR=web/dist`. Font Plus Jakarta Sans ❓ veto. Mascot SVG `web/src/components/Mascot.tsx`. "Company Wide" card only for admins or members of every active department. **+** button = Answer | Search only ❓ (PRD silent). Provider failure -> 503 with Retry.
- Screenshots: `UI images/reference/`. Employee shot shows "Company Wide" (treated as demo). "Web Search" with a space.
- AT-08 `web/tests/visual.spec.ts` (veto): pixelmatch 0.2, max 0.8% differing, chat titles/mascot/Workspace scrollbar masked, 44 px targets at 375 px. Dev deps Playwright 1.63, pixelmatch 7.1, pngjs 7.0.
- Queue Redis (`QB_QUEUE_BACKEND`, SQS possible). Deployment: one EC2 Compose (`docs/DEPLOYMENT.md`). ❓ staging second instance or same server?
- Audit log append-only (trigger) + SHA-256 chain; verify `GET /v1/admin/system/audit-verify`. Micro-batching `backend/retrieval/batching.py`.
- Backups: `pg_dump` + vault tar.gz + manifest to S3 AES256; weekly drill. ❓ retention (35 days proposed).
- Stack versions: Caddy 2.8, pgvector 0.8.0-pg16, Redis 7.4 AOF, uid 10001, log rotation 10×20 MB, Docker `python:3.14-slim`. Obsidian hook calls signed with `QB_VAULT_HOOK_SECRET` (HMAC-SHA256, >= 32 chars, 5-min window); unset = push endpoint off.

### Obsidian (§9)
- Hermes agent and Telegram removed by owner 2026-10-21 (PRD §9/§14 Phase 2 channel not used); Obsidian sync kept, hooks signed with QB_VAULT_HOOK_SECRET. Migration 014 withdraws proposals still waiting for a bot confirmation (versions back to draft).
- Obsidian (owner 2026-10-20, 3 contributors): one private repo per person (`QB_VAULT_CONTRIBUTORS_DIR/<name>.git`); `main` = published, in-force notes their account may see (departments + sensitivity), rewritten after each publication, link, access change; inactive/unlinked = empty. SSH forced command `vault-shell` = only own repo, only pull/push; hooks: push only `proposals/<name>`, no delete/force. Push -> proposal per changed note (create/update/archive); editing a note outside their view refused; same content proposed once; one open change per document; `main` merged into their branch (`-X theirs`), failed merge = `conflict` event, branch untouched. Missed hook calls: worker reconcile every 300 s. Activity: `GET /v1/admin/integrations/obsidian/activity`. Old single shared repo (`QB_VAULT_REMOTE` for contributors) removed: it gave everyone every note.
- ❓ second approver for high-impact (proposed Knowledge Admin); ❓ rejected Obsidian edit (now stays on branch; proposed revert); ❓ Discord now or later.

## 1. Required settings, no default
| Setting | PRD § | Note |
|---|---|---|
| `QB_CHUNK_SIZE`, `QB_CHUNK_OVERLAP` | 13.3 | characters ❓ |
| `QB_MAX_UPLOAD_BYTES` | 51 | ❓ |
| `QB_CANDIDATE_COUNT` | 7, 27 | 20–40 ❓ |
| `QB_FINAL_CHUNK_COUNT` | 7, 27 | 5–8 (5) ❓ |
| `QB_HISTORICAL_TOP_K` | 11.3, 30 | ❓ |
| `QB_ROMAN_URDU_MIN_RATIO` | 22 | ❓ |
| `QB_CONFIDENCE_HIGH/MEDIUM`, `QB_CONFIDENCE_VECTOR_HIGH/MEDIUM` | 31, 32 | placeholders reranker 0.30/0.01, vector 0.65/0.55 ❓ calibrate |
| `QB_GENERATION_PROVIDER`, `QB_GENERATION_MODEL_ID` | 28, 44 | `gpt-4.1-mini` now ❓; Claude needs `QB_GENERATION_MAX_TOKENS` |
| `QB_RERANKER_PROVIDER/MODEL` | 27 | `BAAI/bge-reranker-v2-m3` CPU |
| `QB_RERANK_TOP_K` (3), `QB_RERANK_SKIP_MARGIN` (0.04) | 27 | skip also needs vector >= `QB_CONFIDENCE_VECTOR_HIGH`; others follow in retrieval order |
| `QB_PRIORITY_TIERS_JSON` | 20 | empty = reranker order ❓ |
| `QB_SESSION_TTL_SECONDS`, `QB_SESSION_SECRET` (>=32 chars) | 41 | ❓ TTL |
| `QB_QUERY_INTERPRETATION` | 23 | true: small LLM restatement for non-English questions |
| `QB_FEEDBACK_LEARNING` | 21 | false disables learning |
| `QB_RAW_STORAGE_DIR` | 46 | local dev only |
| `QB_FRONTEND_DIR`, `QB_CORS_ORIGINS` | — | optional |

## 2. Undefined plug-ins (job fails clearly until provided)
`ConversationParser` (§17 Discord export schema ❓ send sample), `MemoryExtractor` (§17.2, §16.2 ❓), `quality_score` (NULL ❓), anonymizer extras for addresses/customer IDs (§18 ❓; done: usernames, emails, phones, cards, secrets; `extra_patterns`).

## 3. Undefined behaviour — what code does
**Access/workflow**
- ❓ `access_level` is a label; enforcement by department only (§10, §42). ❓ no "Company Wide" implicit. ❓ sales memories need `department_id`; sales history only in `sales_coach` (when enabled).
- Submit goes draft->submitted->pending_review in one action. Activating archives the previous active version. Admin direct publish allowed (chain still audited); contributor uploads go to review.
- ❓ No path to `expired`. Managers act via `departments.manager_id`. ❓ `DELETE /v1/documents/{id}` admin only.

**Retrieval/answers**
- Hybrid: union of vector+keyword, de-duplicated; no fusion formula; reranker ranking fused with retrieval (RRF k=60). Current-ness/permissions are hard filters.
- ❓ Keyword = PostgreSQL FTS (`simple`, OR, `ts_rank_cd`), stopwords ignored, not BM25.
- ❓ Confidence = better of reranker probability and vector cosine; low skips LLM (§32), logged as failed question (§35).
- "Successful" historical case = `outcome == "closed"`.
- Section from Markdown/DOCX headings; PDFs: numbered headings only (repeated headers/footers dropped, numbered top heading prefixes sub-sections). ❓ scanned PDFs need OCR (not built); files with no text end failed.
- Chunks: sentence boundary, embedded with title+section (re-index after change); DOCX tables extracted.
- Language: Arabic script -> `urdu`; Latin vs `backend/data/roman_urdu_lexicon.json` markers (186) -> `roman_urdu`/`mixed`/`english`. Phrase table `expand` appends English meaning to search text. ❓ pure Roman Urdu weak: grow lexicon / Vocabulary (`/v1/vocabulary`, admin, taught within 60 s, "Teach a word" on failed questions).
- Follow-ups restated by one small model call; last 6 exchanges (answers cut to 800 chars) in `<conversation>`; reranker reads clean restatement.
- Prompt rules: 7 (user's stated situation, not company facts), 8 language, 9–10 ("Example:" text is not policy; no "worked in past sales" without cases), 11 `<asker>` role/departments tailor tone only, 12 preferences style only, 13 `[not helpful]` answers not repeated, 14 history-only labelling. Retrieved text defanged of fence tags (§52).
- pgvector iterative index scan enabled (needs >= 0.8). Worker does not load reranker. `/v1/search` debug gives `timings` for admins. Questions during processing find nothing.
- ❓ Feedback stored `validated=false`, no validation endpoint.
- Dashboard: ❓ Retrieval Success = last 7 days found share; "Most Asked Topics", No Owner Assigned, Potential Duplicates, Conflicting Policies = null; Outdated = `expired`; not reviewed > 6 months. ❓ dashboard needs `view_department_analytics`.

**API**
- ❓ routes beyond §37 are ours; `GET /v1/health` unauthenticated (`models`: loading|ready). ❓ key permissions `ask, search, documents, sales_memory, feedback`; rate limit per minute in-process.
- `/v1/ask` returns `query_id`, `actions`; mode `general|sales_coach`; sources `title, section, version, updated`; `/v1/search` returns `text, score, source`.
- API keys `qx_live_<random>` (no app name), lifetime 1 h/24 h/1 week/1 month/1 year/never; no departments = all; without `user_id` acts as creating admin; no chats from key calls.
- Chats private per user; admins can't read.
- Login throttle 10 failed/identifier/15 min (lockout possible; next step IP/CAPTCHA); signup limits per IP 5/hour accounts, 30 attempts, 5 emails; question <=4,000 chars; password >=8, not containing name/username/email, >=4 distinct chars. SQS visibility 900 s. Models load in background thread.

**Front-end**
- ❓ Web Search and mic disabled; ❓ **+** modes; ❓ "Ask Manager" not offered; "Report missing knowledge" and "Search documents" are. Employees have no dashboard; Sales Memory/Product Hub screens removed.
- One answer by default: search view shows best match, others behind "Show N more matches"; 2 sources then "+N more".

**Self sign-up/approval**
- `POST /v1/auth/register` public; username 3–30 chars `[a-z0-9._-]` in `employee_id`; pending until approved; correct-password sign-in says "waiting for approval"/"not approved". `GET /v1/auth/signup-options` public.
- Admin approves anyone; manager sees requests for own departments, approves employee/contributor only, grants only own departments; >=1 department required; audited `permission_change`.

**Account menu/personalization**
- Profile `PATCH /v1/auth/profile` (name, picture PNG/JPEG/WebP <=~300 KB, 256 px), password `POST /v1/auth/password`, preferences `PUT /v1/auth/preferences` (<=500 chars, fenced `<user_preferences>`), `DELETE /v1/conversations`. Bulk access `POST /v1/users/bulk-departments`.

**Feedback learning** (`backend/learning/feedback.py`, migration 006; changes order/phrasing, never knowledge)
- Source boost (up−down)/(n+5) for passages with >=3 ratings, shift 0.001×boost; personal style hints (>=3 liked, >=2 disliked, 70%) with "Forget what I learned" switch; optional 👎 reasons; admin Insights -> Answer quality and "Reset what it has learned". Not done: reusing past answers, auto-changing knowledge/thresholds.

- **Launch review 2026-11-24** (owner: "make sure ... there will be no issues"; PRD §8/§10 levels, §9 gap loop; owner-vetoable): proposals, diffs and decisions now also need the reviewer's role to be allowed the access level of the current and the proposed document (before, a publishing Knowledge Admin could read and approve `restricted` changes; an unknown level is denied); Knowledge Admins and Department Reviewers can no longer propose changes to documents above their level; the 👍/👎 report leaves out answers built from a document above the viewer's level (or whose sources no longer exist); an upload is approvable only after it was indexed; withdrawing or rejecting the answer to a missing-info report puts the report back to `open`; the missing-info de-duplication key keeps Urdu letters (only accents are removed), so different Urdu questions are no longer merged (existing keys are unchanged; a repeat of an old Urdu question may open one new report); a full re-index carries on past an unreadable document and reports which failed; an empty model reply gets the PRD not-found text. Implementation choices: model calls time out after 90 s with 1 retry (`MODEL_TIMEOUT_SECONDS`, was the SDK default of 10 minutes); at worker start, jobs still `queued`/`running` with no progress for 24 h are marked failed (`ABANDONED_HOURS`). Web: an error screen with Reload instead of a blank page, a plain message for 5xx/proxy errors, password rule shown, reset-link page links to a new link and back to sign in, sign-in button shows Signing in…, menu closes with Esc, muted text darkened to pass WCAG AA (#646b7d), chat menu visible on touch screens, long words wrap in answers, composer wraps on phones.

**Sales memory**
- Structured JSON import (`backend/sales_memory/importer.py`) stored as-is (field names §16.2, `stage`->`sales_stage`, anonymized, embedded 32/batch); import screen per department; remove via `DELETE /v1/sales-memory/imports/{job_id}`; `GET /v1/sales-memory/imports`. Known gap: interrupted job stays `running`; re-upload.

**Sales Hub conversation export (owner request 2026-12-21; not in the PRD — ❓ owner sign-off needed)**
- What: Fresh Seller client chats in Sales Hub (Portal server, MariaDB `saleshub`) labelled **won** (first non-cancelled fresh order; messages cut after the sale day) or **lost** (status Lost/Blocked/Unresponsive/Skeptical of Scam, or a lost episode). Code: `backend/sales_memory/saleshub_export.py` (runs on the Sales Hub server, read-only SELECTs), `outcomes.py` (won-vs-lost features, seller win rate), `labeler.py` (model labels).
- PRD tension: §15 "no automatic customer data scraping" and "no reading every employee's private chat by default". These are work chats with customers already stored in the company's own system, read only on an explicit owner run, never automatically. No model is trained (§15): output feeds analysis and, after manager review, playbook notes.
- Anonymised on the server before anything leaves: the existing `Anonymizer` + every Sales Hub handle, payment name, chat author and staff name (whole words; the 3,000 words used in the most conversations are kept) + Discord invites/ids. Conversation id = salted hash, salt discarded; sellers = `S<Sales Hub user id>`. Data kept outside the public repo (`Documents/quixotic-sales-data/`).
- MBTI (owner asked) replaced by an observable **buyer style** (`price_focused`, `detail_seeker`, `fast_decider`, `skeptical`, `needs_trust`, `casual_browser`): personality types cannot be read reliably from chat and would be a sensitive label on a customer. ❓ owner.
- Choices, not PRD: label lists in `labeler.py`; price keywords and "portfolio before price" in `outcomes.py`; `MAX_MESSAGES` 300; `COMMON_WORDS` 3,000; seller ranking minimum conversations.
- Blocked: labelling needs a working model key **and** owner approval of the provider for customer chats (§8, §10, §11).

**Chat memory of 7 days (owner request 2026-12-22; not in the PRD; replaces "about 1,000 words" of 2026-10-21)**
- Each chat re-reads its own messages from the last 7 days (`_history`, `backend/api/v1/ask.py`), with the age of older messages. Chats never share memory; only their owner can use them (§6 FR-CHAT-09).
- Limits are my choice, ❓ owner may change them: 8,000 words in full, then 4,000 more words of what the user typed (answers left out). After 7 days the last ~1,000 words still count, so an old chat can be continued.
- Nothing is deleted after 7 days: this is what the AI re-reads, not a retention period (§10 retention still ❓). Facts and prices still come only from current approved knowledge, never from an old answer.
- Pasted images are not remembered for 7 days (nothing is stored).

**Friend-first conversation (owner prompt text 2026-12-22; not in the PRD)**
- The owner's rules are `CONVERSATION_STYLE` in `backend/generation/prompt.py`, used in every answer mode; `CLIENT_VOICE` holds the details for client messages (a "no" or a goodbye is accepted without a pitch, at most one question, never use sad news to sell).
- Two readings are mine: "understand personality" means adapting to how someone talks, never naming a type (`docs/MBTI_POLICY.md`); "never pretend to be human" means Quixotic AI says it is an AI, and a client who asks gets an honest answer that AI helps write the messages.
- Style never overrides prices, approved knowledge, office-only scope or a requested length or format.
- The task router now treats a streamer's own words ("im good on art rn", "heading to bed, ttyl") as a client's message (`tasks.py`).

**Learn only from clients who paid (owner request 2026-12-22; thresholds are my choice, ❓ owner may change them)**
- Search: past-chat examples are limited to outcome `closed` or `partly paid` (`PAID_OUTCOMES`, `backend/database/retrieval_store.py`). Lost and silent chats stay in the table but are never shown to the model.
- Export: `saleshub_export.py --paid-only` keeps a chat only if the first fresh order was not cancelled, the money received minus refunds is above zero, the chat history is complete, and it is a real conversation (at least 20 messages, at least 5 from the client).
- Examples: `backend/sales_memory/paid_examples.py` keeps only moments that decide a sale (price, money worry, needs time, trust, idea, how to pay), at most 8 per chat, before the payment. Left out even though the client paid: fake scarcity, guilt, "usual price" discounts, promises of a delivery time, arguing after a no, and replies to a worried client that show no care. Amounts become [PRICE], so an old price is never reused.
- Word rules pick the moments, not a model; some picks are weak and a manager should review the file before a live import (§15 "nothing auto-approved"). Not imported on the live site: needs the owner's OK and an approved AI provider (§11).
- Fresh Seller first (owner 2026-12-22 "i want fresh seller data in this"): `QB_SALES_HISTORY_DEPARTMENT=Sales - Fresh Seller` makes that department's chats the only sales examples for anyone who may see it (admins were getting a mix with Upseller chats). Upsellers without that department keep their own examples; a department picked in the chat wins.
- "partly paid" (older import) counts as paid because the client did send money; the owner may narrow it to `closed`.

### Client questions (owner 2026-12-22; not in the PRD)
Owner request: know each client's style and needs, suggest two friendly questions, always give the reply first, treat every client equally.
Code: `backend/client_memory/discovery.py`, `GET /v1/clients/{id}/guide`, `POST /v1/clients/{id}/answers`, `POST /v1/clients/{id}/answers/find`,
optional `client_id` on `/v1/ask`, `web/src/components/ClientGuide.tsx`. Test evidence: `docs/qa/client-questions-2026-12-22.md`. Choices made here (owner-vetoable):
- **Question bank**: 5 style and 7 need questions, wording and order in `discovery.py`. Two are suggested at a time (one of each while both kinds are open). An answered or declined question is never suggested again.
- **No MBTI label is stored.** The four letters are worked out on request from single answers and shown only as "seems to lean", with the client's words. Employees see plain advice. One answer per letter is a weak signal, so it is a hint, not a test result. A type the client states themselves ("im an INFP") is refused too, with a message asking for what they like instead; asked for a type, the assistant points to the hints on the client card. Decided 2026-12-22: not kept, ask what they prefer (`docs/MBTI_POLICY.md`).
- **Client voice** (owner 2026-12-22: humble, polite, simple English, empathy, "something magical"): `CLIENT_VOICE` in `prompt.py`, used in every mode. Choices, not PRD: "most sentences under 12 words"; one gentle picture made from the client's own words, left out when they are upset, worried or grieving; formal clients also get easy words (replaces "polished"). Translations are not changed.
- **No income or wealth.** The budget question asks what feels comfortable; answers that mention earnings or what someone can afford are refused with a reason. It is a word check, so an unusual wording can pass. The model is told: same respect, prices, quality and effort for every budget.
- **Answers reuse migration 017** (`source_id` = `question:<id>`); no new migration. A new answer to the same question replaces the old one; history stays.
- **Upset client**: a word list (English, Roman Urdu, two Urdu words) holds the questions back. A miss or false alarm only changes when questions are shown.
- **Find answers in a chat**: the employee pastes it, the model proposes, code drops any quote that is not in the text, the employee saves each one. The pasted text (max 12,000 characters, implementation limit) is not stored. It goes to the configured answer provider, like questions do.
- **What the model gets**: the client's facts and the plain advice, not the client's name or id. An amount the client told us may appear in a reply; discounts, refunds and other terms still need approved knowledge.
- **Chat history** stores only the client id, so a deleted fact leaves no copy in the chat record (the written answer itself may still mention it).
- PRD silent: whether clients are told that these notes are kept, and how long to keep them. Owner decision needed before going live.

## 4. Implementation necessities (veto)
`argon2-cffi`; sessions with SHA-256-hashed 32-byte tokens; `pyotp`+`segno`; Fernet (`cryptography`); SHA-256 API keys; `psycopg` 3 plain SQL + `migrations/*.sql` runner; pgvector `vector(1024)` HNSW cosine (model change = migration + re-index); `sentence-transformers`; `pypdf`, `python-docx`; `boto3`; CPU-only PyTorch; synchronous endpoints; `tenant_id` on business tables; `jobs` table; Caddy HTTPS; Redis queue (60 s socket timeout, blocking wait capped below it; worker loop retries after 5 s on errors); model micro-batch wait bounded by optional `QB_MODEL_QUEUE_TIMEOUT_SECONDS` → 503 + Retry-After 5, abandoned work dropped (❓ owner: value; unset = no limit); `scripts/obsidian_local.py` local contributor repos + Obsidian Git settings (`autoSaveInterval` 2, `autoPullInterval` 5); Obsidian reconcile interval 300 s; `scripts/qa_up.py` QA instance on :8010 against a DB copy; local dev: `scripts/dev_up.py` strips `.env` trailing comments, `.env.example` is a working local template, `requirements-dev.txt` has `moto[server]`; `pillow` (in `requirements-images.txt`, own Docker layer) for image post-processing.

## 5. Not built
PRD §5 non-goals; SSO; Google Drive/website/Notion/Slack/email/CRM sources; Qdrant; Phase 5 (fine-tuning, local LLM, voice, agents); CloudWatch dashboards; infra-as-code; §59 metrics other than Recall@5/@10, MRR.

## 6. Verification
Real PostgreSQL 16 + pgvector 0.8.7 integration (`QB_TEST_DATABASE_URL`), moto AWS, unit tests, real BGE models run. Not run: Gemini/OpenAI/Claude/Bedrock calls (fake generator), Cognito, ECS, RDS, Secrets Manager. Pure Roman Urdu = measured gap (two expected-failure tests in `test_models.py`); calibrate thresholds with `python -m evaluation.run_eval`.
