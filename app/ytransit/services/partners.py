"""Applications partenaires (README §2.1, §17.2, §17.3, §21.3).

- identifiant public + secret affiché une seule fois ; seul un HMAC du secret est conservé ;
- authentification : en-tête « Authorization: Bearer <client_id>.<secret> » ;
- permissions explicites, limite de débit par partenaire, état d'activation ;
- isolation : un partenaire ne voit que ses propres livraisons ; il ne peut ni affecter un coursier,
  ni toucher aux packages, quotas ou règles de régulation.
"""
import base64
import hashlib
import hmac
import ipaddress
import socket
from urllib.parse import urlparse

from flask import current_app
from sqlalchemy import func, select

from ..db import Session
from ..models import Partner, PartnerWebhook
from ..utils import Conflict, DomainError, Forbidden, NotFound, clean_email, token
from . import access
from .common import audit

PERMISSIONS = {
    "deliveries:create": "Créer des livraisons",
    "deliveries:read": "Consulter ses livraisons et leur suivi",
    "deliveries:cancel": "Annuler ses livraisons",
    "couriers:read": "Consulter le profil public du coursier affecté",
    "webhooks:manage": "Gérer ses webhooks",
    "ratings:create": "Transmettre l'évaluation du client",
}
WEBHOOK_EVENTS = {
    "delivery.validated": "Demande validée", "delivery.dispatching": "Recherche d'un coursier",
    "delivery.courier_accepted": "Un coursier accepte", "delivery.assigned": "Coursier affecté",
    "delivery.picked_up": "Colis pris en charge", "delivery.status_changed": "Changement de statut",
    "delivery.completed": "Livraison terminée", "delivery.failed": "Livraison échouée",
    "delivery.cancelled": "Livraison annulée", "delivery.incident": "Incident nécessitant une action",
}


def _mac(secret):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, (secret or "").encode(), hashlib.sha256).hexdigest()


def _fernet():
    from cryptography.fernet import Fernet
    key = hashlib.sha256(("ytransit-webhooks:" + current_app.config["SECRET_KEY"]).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(value):
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value):
    return _fernet().decrypt(value.encode()).decode()


# ------------------------------------------------------------------ gestion
def create(actor, name, contact_email, permissions, rate_limit=120, actor_type="user"):
    if actor_type == "user":
        access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'administration.")
    name = (name or "").strip()
    if len(name) < 2:
        raise DomainError("Nom du partenaire requis.")
    if Session.scalar(select(Partner.id).where(func.lower(Partner.name) == name.lower())):
        raise Conflict("Un partenaire porte déjà ce nom.")
    perms = [p for p in (permissions or []) if p in PERMISSIONS]
    if not perms:
        raise DomainError("Choisissez au moins une permission.")
    try:
        rate_limit = int(rate_limit or 120)
    except ValueError:
        raise DomainError("Limite invalide.")
    if not 10 <= rate_limit <= 10000:
        raise DomainError("Limite de débit entre 10 et 10 000 requêtes par minute.")
    client_id, secret = "ytp_" + token(9).replace("-", "").replace("_", "")[:12].lower(), token(32)
    p = Partner(name=name[:120], client_id=client_id, secret_hash=_mac(secret), secret_hint=secret[-4:],
                permissions=perms, rate_limit_per_min=rate_limit,
                contact_email=clean_email(contact_email) if contact_email else "")
    Session.add(p)
    Session.flush()
    audit(actor, "partner.created", "partner", p.id, after={"name": name, "permissions": ",".join(perms)},
          actor_type=actor_type)
    return p, f"{client_id}.{secret}"


def rotate_secret(actor, partner_id):
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'administration.")
    p = get(partner_id)
    secret = token(32)
    p.secret_hash, p.secret_hint = _mac(secret), secret[-4:]
    audit(actor, "partner.secret_rotated", "partner", p.id)
    return f"{p.client_id}.{secret}"


def update(actor, partner_id, form, self_service=False):
    p = get(partner_id)
    if self_service:  # PATCH /partners/me : uniquement les coordonnées
        if "contact_email" in form:
            p.contact_email = clean_email(form["contact_email"]) if form["contact_email"] else ""
        audit(p.id, "partner.self_updated", "partner", p.id, actor_type="partner")
        return p
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'administration.")
    before = {"status": p.status, "permissions": ",".join(p.permissions or []), "rate": p.rate_limit_per_min}
    if form.get("status") in ("active", "suspended", "revoked"):
        p.status = form["status"]
    perms = form.getlist("permissions") if hasattr(form, "getlist") else form.get("permissions")
    if perms is not None:
        perms = [x for x in perms if x in PERMISSIONS]
        if not perms:
            raise DomainError("Au moins une permission.")
        p.permissions = perms
    if form.get("rate_limit_per_min"):
        p.rate_limit_per_min = max(10, min(10000, int(form["rate_limit_per_min"])))
    if form.get("contact_email") is not None:
        p.contact_email = clean_email(form["contact_email"]) if form["contact_email"] else ""
    audit(actor, "partner.updated", "partner", p.id, before,
          {"status": p.status, "permissions": ",".join(p.permissions), "rate": p.rate_limit_per_min},
          form.get("reason", ""))
    return p


def get(partner_id):
    p = Session.get(Partner, partner_id or "")
    if not p:
        raise NotFound("Partenaire introuvable.")
    return p


def authenticate(header):
    raw = (header or "").removeprefix("Bearer ").strip()
    if "." not in raw:
        return None
    client_id, secret = raw.split(".", 1)
    p = Session.scalar(select(Partner).where(Partner.client_id == client_id[:40]))
    if not p or not hmac.compare_digest(p.secret_hash, _mac(secret)):
        return None
    return p


def require_permission(partner, permission):
    if partner.status != "active":
        raise Forbidden("Application partenaire suspendue ou révoquée.")
    if permission not in (partner.permissions or []):
        raise Forbidden(f"Permission manquante : {permission}.")


# ------------------------------------------------------------------ webhooks
def check_url(url):
    """HTTPS obligatoire en production ; refus des réseaux privés, boucle locale et adresses réservées (SSRF)."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise DomainError("URL de webhook invalide.")
    if parsed.username or parsed.password:
        raise DomainError("Identifiants interdits dans l'URL du webhook.")
    if parsed.hostname.lower() in (current_app.config.get("WEBHOOK_INTERNAL_HOSTS") or set()):
        return parsed  # service interne Cons déclaré explicitement (réseau privé partagé)
    if current_app.config.get("ENV") == "production" and parsed.scheme != "https":
        raise DomainError("Les webhooks doivent utiliser HTTPS.")
    if current_app.config.get("WEBHOOK_ALLOW_PRIVATE"):
        return parsed
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        raise DomainError("Nom d'hôte du webhook introuvable.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise DomainError("Adresse de webhook non publique refusée.")
    return parsed


def add_webhook(partner, url, events):
    check_url(url)
    events = [e for e in (events or []) if e in WEBHOOK_EVENTS]
    if Session.scalar(select(func.count()).select_from(PartnerWebhook).where(
            PartnerWebhook.partner_id == partner.id, PartnerWebhook.active.is_(True))) >= 10:
        raise DomainError("10 webhooks actifs au maximum.")
    secret = "whsec_" + token(24)
    wh = PartnerWebhook(partner_id=partner.id, url=url.strip()[:300], events=events, secret_encrypted=encrypt(secret))
    Session.add(wh)
    Session.flush()
    audit(partner.id, "webhook.created", "webhook", wh.id, after={"url": wh.url}, actor_type="partner")
    return wh, secret


def remove_webhook(partner, webhook_id):
    wh = Session.get(PartnerWebhook, webhook_id or "")
    if not wh or wh.partner_id != partner.id:  # isolation : 404 plutôt que 403
        raise NotFound("Webhook introuvable.")
    wh.active = False
    audit(partner.id, "webhook.deleted", "webhook", wh.id, actor_type="partner")


def webhooks(partner):
    return Session.scalars(select(PartnerWebhook).where(PartnerWebhook.partner_id == partner.id,
                                                        PartnerWebhook.active.is_(True))).all()


def all_partners():
    return Session.scalars(select(Partner).order_by(Partner.name)).all()
