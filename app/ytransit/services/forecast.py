"""Prévisions de demande (README §16) — clairement identifiées comme estimations, avec niveau de confiance.

Méthode : agrégats journaliers par commune (DailyStat) ; demande prévue pour chaque jour de l'horizon =
moyenne des mêmes jours de semaine sur les 4 dernières semaines, pondérée par la tendance des 14 derniers jours.
Confiance = f(quantité d'historique, dispersion). Comparaison à la capacité → risque de saturation.
"""
import statistics
from datetime import timedelta

from sqlalchemy import func, select

from ..db import Session
from ..models import Commune, DailyStat, Delivery, DeliveryOffer, Forecast
from ..utils import utcnow
from . import quotas, regulation, rules

METHOD = "weekday-moving-average-4w+trend"


def aggregate_day(day):
    """(Re)calcule les agrégats d'une journée locale. Idempotent."""
    a, b = quotas.utc_bounds(day, day)
    for c in Session.scalars(select(Commune)).all():
        base = select(func.count()).select_from(Delivery).where(Delivery.pickup_commune_id == c.id,
                                                                Delivery.created_at >= a, Delivery.created_at < b)
        row = Session.scalar(select(DailyStat).where(DailyStat.day == day, DailyStat.commune_id == c.id,
                                                     DailyStat.sector_id == ""))
        if row is None:
            row = DailyStat(day=day, commune_id=c.id, sector_id="")
            Session.add(row)
        row.requests = Session.scalar(base) or 0
        row.delivered = Session.scalar(base.where(Delivery.status == "DELIVERED")) or 0
        row.failed = Session.scalar(base.where(Delivery.status == "FAILED")) or 0
        row.unassigned = Session.scalar(base.where(Delivery.escalated_at.is_not(None))) or 0
        row.offers = Session.scalar(select(func.count()).select_from(DeliveryOffer).join(
            Delivery, Delivery.id == DeliveryOffer.delivery_id).where(
            Delivery.pickup_commune_id == c.id, DeliveryOffer.created_at >= a, DeliveryOffer.created_at < b)) or 0
    Session.flush()


def forecast_commune(commune, start, days=7):
    hist_start = start - timedelta(days=28)
    rows = {r.day: r.requests for r in Session.scalars(select(DailyStat).where(
        DailyStat.commune_id == commune.id, DailyStat.sector_id == "", DailyStat.day >= hist_start,
        DailyStat.day < start))}
    daily = []
    spreads = []
    for i in range(days):
        d = start + timedelta(days=i)
        same = [rows.get(d - timedelta(days=7 * k), 0) for k in range(1, 5)]
        daily.append(sum(same) / 4)
        if any(same):
            spreads.append(statistics.pstdev(same) / (sum(same) / 4 or 1))
    recent = [rows.get(start - timedelta(days=k), 0) for k in range(1, 15)]
    first, second = sum(recent[7:]) or 0, sum(recent[:7]) or 0
    trend = (second / first) if first else 1.0
    trend = max(0.7, min(1.5, trend))
    predicted = round(sum(daily) * trend, 1)
    coverage = len([v for v in rows.values() if v]) / 28
    dispersion = statistics.mean(spreads) if spreads else 1.0
    confidence = round(max(0.05, min(0.95, coverage * (1 - min(0.9, dispersion)))), 2)
    data = rules.current()
    cap = regulation.commune_capacity(commune, data)
    capacity_available = cap["active_couriers"] * int(data["capacity"]["offers_per_courier_month"]) * days / 30
    risk = round(predicted / capacity_available, 3) if capacity_available else (1.0 if predicted else 0.0)
    fc = Session.scalar(select(Forecast).where(Forecast.scope_type == "commune", Forecast.scope_id == commune.id,
                                               Forecast.horizon_start == start, Forecast.horizon_days == days))
    if fc is None:
        fc = Forecast(scope_type="commune", scope_id=commune.id, horizon_start=start, horizon_days=days)
        Session.add(fc)
    fc.predicted_demand, fc.confidence, fc.method = predicted, confidence, METHOD
    fc.capacity_needed = round(predicted / max(1, int(data["capacity"]["offers_per_courier_month"]) * days / 30), 1)
    fc.capacity_available, fc.saturation_risk = round(capacity_available, 1), risk
    fc.details = {"daily": [round(x, 1) for x in daily], "trend": round(trend, 3), "history_days": len(rows),
                  "dispersion": round(dispersion, 3)}
    return fc


def run(today=None):
    today = today or quotas.local_today()
    yesterday = today - timedelta(days=1)
    aggregate_day(yesterday)
    n = 0
    for c in Session.scalars(select(Commune).where(Commune.active.is_(True))).all():
        forecast_commune(c, today, 7)
        n += 1
    return n


def latest(user=None):
    from . import access
    q = select(Forecast).where(Forecast.created_at >= utcnow() - timedelta(days=8)).order_by(
        Forecast.saturation_risk.desc())
    rows = Session.scalars(q).all()
    scope = access.commune_ids_in_scope(user) if user else None
    seen, out = set(), []
    for f in rows:
        if f.scope_id in seen or (scope is not None and f.scope_id not in scope):
            continue
        seen.add(f.scope_id)
        out.append(f)
    return out
