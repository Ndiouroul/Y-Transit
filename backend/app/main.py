"""API Y-Transit (reconstruction avec données réelles, FastAPI)."""
from __future__ import annotations

import logging
import os
from arango import ArangoClient

from fastapi import FastAPI

from containers.bootstrap.config.settings import Settings
from containers.bootstrap.init_bootstrap.init import initialize

logger = logging.getLogger(__name__)

settings = Settings.from_env()
try:
    initialize(settings)
except Exception as exc:  # noqa: BLE001 - démarrage tolérant
    logger.warning("Bootstrap incomplet : %s", exc)

# Initialisation client ArangoDB
arango_client = ArangoClient(hosts=settings.arango.url)
arango_db = arango_client.db(
    settings.arango.database,
    username=settings.arango.username,
    password=settings.arango.password
)

app = FastAPI(title="Y-Transit backend", version="0.0.0-reconstruction")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "project": settings.project, "placeholder": False}

@app.get("/")
async def index() -> dict:
    return {
        "message": "Y-Transit — reconstruction en cours",
        "docs": "/docs",
        "health": "/health",
        "api_vehicules": "/api/v1/vehicules",
        "api_clients": "/api/v1/clients",
    }

@app.get("/api/v1/vehicules")
async def list_vehicules() -> dict:
    """Liste des véhicules depuis ArangoDB."""
    try:
        collection = arango_db.collection("vehicules")
        documents = list(collection)
        return {"vehicules": documents, "count": len(documents)}
    except Exception as e:
        logger.warning("Impossible de récupérer les véhicules: %s", e)
        return {"vehicules": [], "count": 0, "error": str(e)}

@app.get("/api/v1/clients")
async def list_clients() -> dict:
    """Liste des clients depuis ArangoDB."""
    try:
        collection = arango_db.collection("clients")
        documents = list(collection)
        return {"clients": documents, "count": len(documents)}
    except Exception as e:
        logger.warning("Impossible de récupérer les clients: %s", e)
        return {"clients": [], "count": 0, "error": str(e)}
