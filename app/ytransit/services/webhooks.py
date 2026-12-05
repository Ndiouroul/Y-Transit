"""Webhooks partenaires signés, avec nouvelles tentatives (README §17.7).

Signature : en-tête « X-YTransit-Signature: t=<horodatage>,v1=<HMAC-SHA256(secret, t + '.' + corps)> ».
Chaque événement porte un identifiant unique (déduplication côté partenaire) et un horodatage.
Échecs : nouvelles tentatives à intervalle croissant (1, 2, 4… minutes, 12 tentatives, ~3 jours).
"""
import hashlib
import hmac
import json
import time
import uuid
from datetime import timedelta

import requests
from flask import current_app
from sqlalchemy import select

from ..db import Session
from ..models import Delivery, PartnerWebhook, WebhookDelivery
from ..utils import utcnow
from . import partners

MAX_ATTEMPTS = 12

# Correspondance des états internes (§13.3) vers les libellés d'intégration proposés par Y-Food (README 4 §6).
PARTNER_STATUS = {
    "CREATED": "requested", "VALIDATED": "requested", "PENDING_DISPATCH": "searching_courier",
    "OFFERING": "searching_courier", "ASSIGNED": "courier_assigned", "PICKUP_PENDING": "courier_arriving",
    "PICKED_UP": "picked_up", "IN_TRANSIT": "in_transit", "RELAY_PENDING": "in_transit", "RELAYED": "in_transit",
    "DELIVERY_PENDING": "at_destination", "DELIVERED": "delivered", "FAILED": "delivery_failed",
    "CANCELLED": "cancelled", "DISPUTED": "incident",
}


def sign(secret, timestamp, body):
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def delivery_payload(d):
    from .deliveries import serialize
    return serialize(d, for_partner=True)


def enqueue(delivery, event_type, extra=None):
    """Prépare l'envoi de l'événement à chaque webhook actif du partenaire propriétaire."""
    hooks = Session.scalars(select(PartnerWebhook).where(PartnerWebhook.partner_id == delivery.partner_id,
                                                         PartnerWebhook.active.is_(True))).all()
    if not hooks:
        return 0
    event_id = "evt_" + uuid.uuid4().hex
    payload = {"id": event_id, "type": event_type, "created_at": utcnow().isoformat() + "Z",
               "data": {"delivery": delivery_payload(delivery), **(extra or {})}}
    count = 0
    for wh in hooks:
        if wh.events and event_type not in wh.events:
            continue
        Session.add(WebhookDelivery(webhook_id=wh.id, partner_id=delivery.partner_id, event_id=event_id,
                                    event_type=event_type, payload=payload))
        count += 1
    return count


def _send(wd):
    wh = Session.get(PartnerWebhook, wd.webhook_id)
    if not wh or not wh.active:
        wd.status, wd.last_error = "failed", "Webhook désactivé"
        return False
    try:
        partners.check_url(wh.url)  # revérifié à chaque envoi (changement DNS)
    except Exception as exc:
        wd.last_error = str(exc)[:255]
        return False
    body = json.dumps(wd.payload, separators=(",", ":"), ensure_ascii=False).encode()
    ts = str(int(time.time()))
    headers = {"Content-Type": "application/json", "User-Agent": "Y-Transit-Webhooks/1.0",
               "X-YTransit-Event": wd.event_type, "X-YTransit-Event-Id": wd.event_id,
               "X-YTransit-Signature": f"t={ts},v1={sign(partners.decrypt(wh.secret_encrypted), ts, body)}"}
    try:
        resp = requests.post(wh.url, data=body, headers=headers, timeout=current_app.config["WEBHOOK_TIMEOUT"],
                             allow_redirects=False)
        wd.last_status_code = resp.status_code
        if 200 <= resp.status_code < 300:
            return True
        wd.last_error = f"HTTP {resp.status_code}"
    except requests.RequestException as exc:
        wd.last_error = type(exc).__name__
    return False


def process(limit=100):
    now = utcnow()
    due = Session.scalars(select(WebhookDelivery).where(WebhookDelivery.status == "pending",
                                                        WebhookDelivery.next_attempt_at <= now)
                          .order_by(WebhookDelivery.next_attempt_at).limit(limit)).all()
    sent = failed = 0
    for wd in due:
        wd.attempts += 1
        if _send(wd):
            wd.status, wd.sent_at = "sent", utcnow()
            sent += 1
        elif wd.attempts >= MAX_ATTEMPTS:
            wd.status = "failed"
            failed += 1
            from .quality import record
            record("communication", "webhook.failed", f"Webhook {wd.event_type} non délivré après "
                   f"{wd.attempts} tentatives ({wd.last_error}).", delivery_id=wd.payload.get("data", {})
                   .get("delivery", {}).get("id"))
        else:
            wd.next_attempt_at = utcnow() + timedelta(minutes=2 ** min(wd.attempts - 1, 10))
        Session.commit()
    return {"sent": sent, "failed": failed}


def history(partner_id, limit=100):
    return Session.scalars(select(WebhookDelivery).where(WebhookDelivery.partner_id == partner_id)
                           .order_by(WebhookDelivery.created_at.desc()).limit(limit)).all()


def retry(actor, wd_id):
    from . import access
    access.require(access.has_role(actor, "admin", "ops_manager", "support"), "Réservé à l'exploitation.")
    wd = Session.get(WebhookDelivery, wd_id or "")
    if wd and wd.status == "failed":
        wd.status, wd.attempts, wd.next_attempt_at = "pending", 0, utcnow()
    return wd


def stats():
    from sqlalchemy import func
    rows = Session.execute(select(WebhookDelivery.status, func.count()).group_by(WebhookDelivery.status)).all()
    return {s: c for s, c in rows}


def delivery_for(wd):
    return Session.get(Delivery, (wd.payload.get("data", {}).get("delivery", {}) or {}).get("id", ""))
