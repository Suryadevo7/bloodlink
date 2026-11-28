"""bloodlink app API: FastAPI application factory."""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from . import db
from .middleware import RateLimit, SecurityHeaders
from .routers import auth, banks, me, privacy, requests, stock, ws
from .settings import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app() -> FastAPI:
    settings.validate()
    app = FastAPI(title="bloodlink app API", version="0.1.0",
                  description="Blood shortage alerts and donor matching for Indian blood banks.")
    app.add_middleware(SecurityHeaders)
    app.add_middleware(RateLimit)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"],
                       allow_headers=["*"], allow_credentials=False)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(banks.router)
    app.include_router(stock.router)
    app.include_router(requests.router)
    app.include_router(ws.router)
    app.include_router(privacy.router)

    @app.get("/health", tags=["ops"])
    def health():
        with db.engine().connect() as c:
            c.execute(text("SELECT 1"))
        return {"status": "ok", "env": settings.app_env, "demo_mode": settings.demo_mode}

    return app


app = create_app()
