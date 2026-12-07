"""Tâches planifiées (worker Y-Transit).

Fréquentes (à chaque tick) : expiration des offres, distribution des files, webhooks, libération des blocs de
compensation, expiration des sanctions, comptabilisation locale.
Quotidiennes (une seule fois par jour, verrou JobRun) : fin des cycles mensuels, évaluation des compensations,
expiration des droits / propositions / invitations / paiements abandonnés, performance, régulation, prévisions,
nettoyage des clés d'idempotence.
"""
import logging
from datetime import timedelta

from sqlalchemy import delete

from ..db import Session
from ..models import ApiRequestLog, IdempotencyKey
from ..utils import utcnow
from . import compensation, dispatch, forecast, payments, performance, quality, quotas, regulation, webhooks
from .common import claim_job, finish_job

log = logging.getLogger("ytransit.jobs")


def _step(report, name, fn):
    try:
        report[name] = fn()
        Session.commit()
    except Exception:
        Session.rollback()
        log.exception("Tâche %s en échec", name)
        report[name] = "error"


def tick():
    report = {}
    _step(report, "offers_expired", dispatch.expire_offers)
    _step(report, "dispatched", dispatch.process_queue)
    _step(report, "sanctions_ended", quality.expire_sanctions)
    _step(report, "comp_blocks", compensation.release_blocks)
    _step(report, "webhooks", webhooks.process)
    from . import platform
    _step(report, "backups", platform.scheduled)
    from . import graph
    _step(report, "graph", graph.sync)
    from . import ai_review as courier_ai
    _step(report, "ai_reviews", courier_ai.run)
    day = quotas.local_today()
    run = claim_job("daily", f"daily:{day.isoformat()}")
    Session.commit()
    if run:
        daily = {}
        _step(daily, "cycles_ended", lambda: quotas.renew_cycles(day))
        _step(daily, "compensations", compensation.evaluate_ended)
        _step(daily, "rights_expired", compensation.expire_rights)
        _step(daily, "upgrades_expired", payments.expire_upgrades)
        _step(daily, "payments_cleaned", payments.cleanup_stale)
        _step(daily, "invitations_expired", quality.expire_recommendations)
        _step(daily, "performance", performance.refresh_all)
        _step(daily, "regulation", regulation.run_daily)
        _step(daily, "forecasts", lambda: forecast.run(day))
        _step(daily, "idempotency_purged",
              lambda: Session.execute(delete(IdempotencyKey).where(IdempotencyKey.expires_at < utcnow())).rowcount)
        _step(daily, "api_logs_purged", lambda: Session.execute(delete(ApiRequestLog).where(
            ApiRequestLog.created_at < utcnow() - timedelta(days=30))).rowcount)
        _step(daily, "accounting_backups", platform.check_accounting_backups)
        finish_job(run, **{k: str(v) for k, v in daily.items()})
        Session.commit()
        report["daily"] = daily
    try:
        from . import accounting_client
        report["accounting"] = accounting_client.sync()
    except Exception:
        Session.rollback()
        log.exception("Comptabilisation locale en échec")
    return report
