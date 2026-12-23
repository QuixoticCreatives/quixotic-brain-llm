"""FastAPI application (PRD §49). Run: uvicorn backend.main:app"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .api.services import Services, build_services
from .api.v1 import portal as portal_api
from .api.v1 import (admin, ask, auth, chats, clients, conversations, feedback, gaps, insights, integrations, knowledge, sales, system, translate,
                     vocabulary)
from .config import get_settings
from .retrieval.batching import ModelBusy


# Security hardening 2026-11-14 (audit F2): only this site's own scripts run. Styles also allow inline (React style attributes)
# and Google Fonts; images allow data:/blob: for pasted screenshots and avatars. HSTS, nosniff, frame and referrer headers come
# from Caddy (deploy/Caddyfile).
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self'; media-src 'self' blob:; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def create_app(services: Optional[Services] = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if services is None:                 # tests inject fakes; production builds the real collaborators here
            app.state.services = build_services(get_settings())
        yield

    app = FastAPI(title="Quixotic Brain", version="v1", lifespan=lifespan)
    if services is not None:
        app.state.services = services

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):     # security hardening 2026-11-14 (audit F2)
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        return response

    @app.exception_handler(ModelBusy)
    async def _busy(_: Request, exc: ModelBusy):          # overload: fail fast and retryable instead of hanging everyone
        return JSONResponse({"detail": str(exc)}, status_code=503, headers={"Retry-After": "5"})
    for r in (insights.router, auth.router, admin.public, ask.router, knowledge.router, knowledge.admin, gaps.router, system.router, integrations.router, integrations.admin, sales.router,
              feedback.router, admin.router, chats.router, conversations.router, vocabulary.router, translate.router, clients.router, portal_api.router):
        app.include_router(r)
    # Optional, for hosting the front-end elsewhere (stack: Vercel). Comma-separated origins; unset = no CORS.
    origins = [o.strip() for o in os.environ.get("QB_CORS_ORIGINS", "").split(",") if o.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])
    # Optional, for local use: serve the static front-end from the API (same origin, no CORS needed).
    frontend = os.environ.get("QB_FRONTEND_DIR")
    if frontend and Path(frontend).is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = create_app()
