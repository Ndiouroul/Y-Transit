"""Analyse par l'IA (Y-GPU) des pièces des coursiers en attente de vérification (readme_cons §11, §19.12).

Y-GPU lit les pièces (identité, permis, carte grise, photo) et propose les champs lus, les incohérences et les
points à contrôler ; l'opérateur territorial décide toujours (couriers.verify). Sans Y-GPU, rien ne change.
"""
from sqlalchemy import select

from ..db import Session
from ..models import Courier
from ..socle import ai_review
from ..utils import new_id
from .couriers import DOCUMENT_KINDS, missing_documents

SCHEMA = {"fields": [
    {"name": "nom", "type": "text", "required": True},
    {"name": "prenom", "type": "text", "required": True},
    {"name": "numero_piece", "type": "identifier", "required": True},
    {"name": "date_expiration_piece", "type": "date", "required": False},
    {"name": "numero_permis", "type": "identifier", "required": False},
    {"name": "categorie_permis", "type": "text", "required": False},
    {"name": "immatriculation", "type": "identifier", "required": False},
]}


def _build(courier):
    def build():
        keys = [courier.documents[k] for k in DOCUMENT_KINDS if (courier.documents or {}).get(k)]
        entity = {"type": "courier_documents", "id": courier.id, "version": 1,
                  "texts": [f"{DOCUMENT_KINDS[k]} : pièce fournie" for k in DOCUMENT_KINDS if k in courier.documents],
                  "data": {"declared_name": courier.user.display_name if hasattr(courier.user, "display_name")
                           else "", "transport_type": courier.transport_type},
                  "images": ai_review.media(keys)}
        context = {"operation": "CREATE", "task": "document", "document_type": "dossier_coursier",
                   "domain": "livraison", "schema": SCHEMA}
        return entity, context
    return build


def run(limit=5):
    """Fait avancer les analyses des dossiers complets en attente (appelé par le worker)."""
    done = 0
    rows = Session.scalars(select(Courier).where(Courier.verification_status == "pending")
                           .order_by(Courier.joined_at).limit(50)).all()
    for c in rows:
        if done >= limit or missing_documents(c):
            continue
        review = c.ai_review or {}
        if review.get("state") in ("done", "refused", "disabled"):
            continue
        c.ai_review = ai_review.advance(review, _build(c), new_id("cdv_"))
        done += 1
    return done
