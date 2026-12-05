"""Performance et fiabilité des coursiers (README §14).

Indicateurs sur une fenêtre glissante (90 jours) : taux de réussite, ponctualité (durée réelle ≤ estimée + 25 %),
acceptation, expiration sans réponse, échecs imputables, note moyenne, litiges. Le score de fiabilité est une
moyenne pondérée versionnée (règles « reliability_weights »). Les coursiers récents reçoivent un score neutre.
"""
from datetime import timedelta

from sqlalchemy import func, select

from ..db import Session
from ..models import Courier, DeliveryOffer, DeliverySegment, Incident, Rating
from ..utils import utcnow
from . import rules

WINDOW_DAYS = 90
NEUTRAL = 0.7


def metrics(courier, days=WINDOW_DAYS):
    since = utcnow() - timedelta(days=days)
    offers = Session.execute(select(DeliveryOffer.status, DeliveryOffer.expiry_cause, func.count()).where(
        DeliveryOffer.courier_id == courier.id, DeliveryOffer.presented_at >= since)
        .group_by(DeliveryOffer.status, DeliveryOffer.expiry_cause)).all()
    presented = sum(c for _, _, c in offers)
    accepted = sum(c for s, _, c in offers if s == "accepted")
    expired = sum(c for s, cause, c in offers if s == "expired" and cause == "no_response")
    segs = Session.scalars(select(DeliverySegment).where(DeliverySegment.courier_id == courier.id,
                                                         DeliverySegment.assigned_at >= since,
                                                         DeliverySegment.status.in_(("completed", "failed")))).all()
    done = [s for s in segs if s.status == "completed"]
    failed = [s for s in segs if s.status == "failed"]
    on_time = [s for s in done if s.actual_duration_min is not None and s.estimated_duration_min and
               s.actual_duration_min <= s.estimated_duration_min * 1.25]
    timed = [s for s in done if s.actual_duration_min is not None and s.estimated_duration_min]
    avg_rating, n_ratings = Session.execute(select(func.avg(Rating.score), func.count()).where(
        Rating.courier_id == courier.id, Rating.status == "published", Rating.created_at >= since)).one()
    disputes = Session.scalar(select(func.count()).select_from(Incident).where(
        Incident.courier_id == courier.id, Incident.is_dispute.is_(True), Incident.created_at >= since)) or 0
    total = len(segs)
    return {
        "presented": presented, "accepted": accepted, "expired": expired, "deliveries": len(done),
        "failed": len(failed), "ratings": n_ratings or 0, "disputes": disputes,
        "success_rate": round(len(done) / total, 3) if total else None,
        "on_time_rate": round(len(on_time) / len(timed), 3) if timed else None,
        "acceptance_rate": round(accepted / presented, 3) if presented else None,
        "expiry_rate": round(expired / presented, 3) if presented else None,
        "failure_rate": round(len(failed) / total, 3) if total else None,
        "avg_rating": round(float(avg_rating), 2) if avg_rating is not None else None,
        "dispute_rate": round(disputes / total, 3) if total else None,
    }


def score(m, data=None):
    w = (data or rules.current())["reliability_weights"]
    if (m["deliveries"] + m["failed"]) < 3 and m["presented"] < 5:
        return NEUTRAL
    parts = {
        "success": m["success_rate"], "on_time": m["on_time_rate"], "acceptance": m["acceptance_rate"],
        "expiry": None if m["expiry_rate"] is None else 1 - m["expiry_rate"],
        "cancellation": None if m["failure_rate"] is None else 1 - m["failure_rate"],
        "rating": None if m["avg_rating"] is None else (m["avg_rating"] - 1) / 4,
        "disputes": None if m["dispute_rate"] is None else 1 - min(1.0, m["dispute_rate"] * 5),
    }
    num = den = 0.0
    for k, v in parts.items():
        if v is None:
            continue
        num += float(w.get(k, 0)) * v
        den += float(w.get(k, 0))
    return round(num / den, 3) if den else NEUTRAL


def trust_level(m, s):
    if m["deliveries"] < 10:
        return "new"
    if s >= 0.85:
        return "trusted"
    if s < 0.55:
        return "watch"
    return "standard"


def refresh(courier):
    m = metrics(courier)
    s = score(m)
    courier.performance_score = s
    courier.reliability = {k: v for k, v in m.items()} | {"score": s}
    courier.trust_level = trust_level(m, s)
    return m, s


def refresh_all():
    n = 0
    for c in Session.scalars(select(Courier).where(Courier.verification_status == "verified")):
        refresh(c)
        n += 1
    return n


def public_metrics(courier):
    r = courier.reliability or {}
    return {"deliveries": r.get("deliveries", 0), "avg_rating": r.get("avg_rating"),
            "success_rate": r.get("success_rate"), "trust_level": courier.trust_level}
