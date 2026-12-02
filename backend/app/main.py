"""API et interface Y-Transit (reconstruction avec données réelles).

Le service expose :
- une interface web (accueil, connexion, inscription) servie en HTML ;
- une API JSON de reconstruction (`/api/v1/*`) ;
- les points de contrôle de santé.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from urllib.parse import parse_qs

from arango import ArangoClient
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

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
    password=settings.arango.password,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

app = FastAPI(title="Y-Transit", version="0.0.0-reconstruction")
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SECRET_KEY", "y-transit-dev-secret"),
)


def _render(name: str, **context: str) -> HTMLResponse:
    """Rend un template HTML statique en substituant de simples marqueurs."""
    html = (TEMPLATES_DIR / name).read_text(encoding="utf-8")
    for key, value in context.items():
        html = html.replace("{{ " + key + " }}", value)
    return HTMLResponse(content=html)


async def _form(request: Request) -> dict[str, str]:
    """Lit un formulaire urlencodé sans dépendance à python-multipart."""
    body = (await request.body()).decode("utf-8")
    parsed = parse_qs(body)
    return {key: values[0] for key, values in parsed.items() if values}


def _pop_flash(request: Request) -> str:
    """Récupère puis efface le message flash de la session."""
    message = request.session.pop("flash", "")
    if not message:
        return ""
    kind = request.session.pop("flash_kind", "info")
    return f'<div class="flash {kind}">{message}</div>'


def _auth_nav(request: Request) -> str:
    email = request.session.get("email")
    if email:
        return (
            f'<span class="nav-user">{email}</span>'
            f'<a class="nav-login" href="/logout">Déconnexion</a>'
        )
    return (
        '<a class="nav-login" href="/login">Connexion</a>'
        '<a class="nav-signup" href="/register">Inscription</a>'
    )


# ---------------------------------------------------------------------------
# Interface web
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return _render(
        "index.html",
        auth=_auth_nav(request),
        flash=_pop_flash(request),
        project=settings.project,
    )


@app.get("/login", response_class=HTMLResponse)
async def login_get(request: Request) -> HTMLResponse:
    return _render("login.html", flash=_pop_flash(request))


@app.post("/login")
async def login_post(request: Request) -> RedirectResponse:
    form = await _form(request)
    email = (form.get("email") or "").strip()
    password = form.get("password") or ""
    if not email or not password:
        request.session["flash"] = "Renseignez votre e-mail et votre mot de passe."
        request.session["flash_kind"] = "danger"
        return RedirectResponse(url="/login", status_code=303)
    request.session["email"] = email
    request.session["flash"] = f"Bienvenue {email} !"
    request.session["flash_kind"] = "success"
    return RedirectResponse(url="/", status_code=303)


@app.get("/register", response_class=HTMLResponse)
async def register_get(request: Request) -> HTMLResponse:
    return _render("register.html", flash=_pop_flash(request))


@app.post("/register")
async def register_post(request: Request) -> RedirectResponse:
    form = await _form(request)
    name = (form.get("name") or "").strip()
    email = (form.get("email") or "").strip()
    password = form.get("password") or ""
    confirmation = form.get("confirmation") or ""
    if not name or not email or not password:
        request.session["flash"] = "Tous les champs obligatoires doivent être renseignés."
        request.session["flash_kind"] = "danger"
        return RedirectResponse(url="/register", status_code=303)
    if password != confirmation:
        request.session["flash"] = "Les deux mots de passe ne correspondent pas."
        request.session["flash_kind"] = "danger"
        return RedirectResponse(url="/register", status_code=303)
    request.session["email"] = email
    request.session["flash"] = "Votre compte a bien été créé."
    request.session["flash_kind"] = "success"
    return RedirectResponse(url="/", status_code=303)


@app.get("/logout")
async def logout(request: Request) -> RedirectResponse:
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


# ---------------------------------------------------------------------------
# Santé & API de reconstruction
# ---------------------------------------------------------------------------
@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "project": settings.project, "placeholder": False}


@app.get("/api")
async def api_index() -> dict:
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
    except Exception as e:  # noqa: BLE001
        logger.warning("Impossible de récupérer les véhicules: %s", e)
        return {"vehicules": [], "count": 0, "error": str(e)}


@app.get("/api/v1/clients")
async def list_clients() -> dict:
    """Liste des clients depuis ArangoDB."""
    try:
        collection = arango_db.collection("clients")
        documents = list(collection)
        return {"clients": documents, "count": len(documents)}
    except Exception as e:  # noqa: BLE001
        logger.warning("Impossible de récupérer les clients: %s", e)
        return {"clients": [], "count": 0, "error": str(e)}
