"""API Y-Transit (placeholder de reconstruction, FastAPI)."""
from __future__ import annotations

import logging

from fastapi import FastAPI

from containers.bootstrap.config.settings import Settings
from containers.bootstrap.init_bootstrap.init import initialize

logger = logging.getLogger(__name__)

settings = Settings.from_env()
try:
    initialize(settings)
except Exception as exc:  # noqa: BLE001 - démarrage tolérant
    logger.warning("Bootstrap incomplet : %s", exc)

app = FastAPI(title="Y-Transit backend", version="0.0.0-reconstruction")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "project": settings.project, "placeholder": True}

@app.get("/")
async def index() -> dict:
    return {
        "message": "Y-Transit —placeholder",
        "docs": "/docs",
        "health": "/health",
    }
