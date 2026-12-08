"""Configuration commerciale et opérationnelle versionnée (README §6.2, §29, §33).

Toutes les valeurs (grille, quotas, compensations, ratio, blocs, densité, délais, critères) vivent ici, en base,
sous forme de versions immuables : toute modification crée une nouvelle version. Une souscription conserve la
version applicable à son activation. Aucun montant ni quota n'est dispersé dans le code des moteurs.
"""
import copy
import json

from sqlalchemy import func, select

from ..db import Session
from ..models import RulesVersion
from ..utils import DomainError
from .common import audit

DEFAULTS = {
    "packages": [  # §6.2 — grille officielle
        {"code": "classic", "name": "Classic", "price": 0, "monthly_quota": 25, "compensation_cap": 0},
        {"code": "p5000", "name": "Package 5 000", "price": 5000, "monthly_quota": 60, "compensation_cap": 5},
        {"code": "p7000", "name": "Package 7 000", "price": 7000, "monthly_quota": 90, "compensation_cap": 10},
        {"code": "p10000", "name": "Package 10 000", "price": 10000, "monthly_quota": 120, "compensation_cap": 15},
        {"code": "p15000", "name": "Package 15 000", "price": 15000, "monthly_quota": 150, "compensation_cap": 20},
        {"code": "p20000", "name": "Package 20 000", "price": 20000, "monthly_quota": 200, "compensation_cap": 25},
    ],
    "cycle": {"anchor": "calendar_month"},  # renouvellement le 1er du mois (§33.1, valeur provisoire)
    # Ordre explicite de consommation des sources (§20.3) : une seule source par offre.
    "consumption_order": ["monthly", "compensation", "direct_offers"],
    "commercial_ratio": {"paid_per_active": 3, "grace_days_new_group": 30, "min_group_size": 1},  # §8
    "compensation": {"block_size": 5, "validity_days": 90, "carryover_cap": 25,
                     "release_lookahead_days": 7},  # §7.6, §7.7
    "density": {"step_percent": 5, "rounding": "ceil", "min_saturation": 0.9, "sustained_days": 14},  # §3.6
    "integration": {"days": 30, "min_deliveries": 10},  # §8.4
    # Valeur maximale d'une livraison (valeur déclarée ou montant à encaisser, F CFA) selon le niveau du coursier :
    # photo de profil seule → petites livraisons ; papiers vérifiés → sans plafond (0).
    "papers": {"photo_max_value": 5000, "verified_max_value": 0},
    "offers": {"present_seconds": 45, "response_seconds": 90},  # §12.6 — délais de présentation / réponse
    "dispatch": {"retry_seconds": 60, "escalate_after_attempts": 5, "max_candidates": 25,
                 "leader_fallback_only": False, "allow_neighbour_communes": True,
                 "neighbour_radius_km": 8, "weights": {"distance": 0.35, "fairness": 0.30, "reliability": 0.20,
                                                       "capacity": 0.15}},
    "capacity": {"offers_per_courier_month": 50, "saturation_alert": 0.9, "underuse_alert": 0.4},  # §3.5
    "upgrade": {"min_deliveries": 20, "min_success_rate": 0.92, "min_on_time_rate": 0.85,
                "min_acceptance_rate": 0.6, "min_reliability": 0.75, "proposal_days": 7,
                "min_usage_ratio": 0.8},  # §9.2
    "recommendation": {"min_reliability": 0.7, "min_deliveries": 15, "exceptional_min_reliability": 0.5},  # §10
    "reliability_weights": {"success": 0.30, "on_time": 0.20, "acceptance": 0.10, "expiry": 0.10,
                            "cancellation": 0.10, "rating": 0.10, "disputes": 0.10},  # §14.3
    "sanctions": {"default_days": {"restriction": 7, "offer_suspension": 7, "admin_suspension": 30}},
    "transport": {  # vitesse moyenne (km/h), charge maximale (kg), livraisons longues autorisées
        "foot": {"speed": 4.5, "max_kg": 5, "long_haul": False},
        "bicycle": {"speed": 12, "max_kg": 10, "long_haul": False},
        "moto": {"speed": 25, "max_kg": 30, "long_haul": True},
        "car": {"speed": 28, "max_kg": 150, "long_haul": True},
        "van": {"speed": 24, "max_kg": 800, "long_haul": True},
    },
    "routing": {"detour_factor": 1.3, "pickup_wait_min": 5, "dropoff_wait_min": 5, "max_leg_km": 25},
    # Tarifs facturés aux partenaires (FCFA) : base + par km, par type de livraison (§13.1)
    "delivery_fees": {"intra_department": {"base": 1000, "per_km": 150},
                      "inter_department": {"base": 2500, "per_km": 175},
                      "regional": {"base": 4000, "per_km": 200}},
    # Aucun produit Direct Offers n'est validé tant qu'il n'a pas été défini ici (§11.6).
    "direct_offers": {"products": [], "require_max_package": True, "require_commune_activation": True},
    "ratings": {"window_days": 7},
    "engine_version": "1.0.0",
}


def _validate(data):
    pk = data.get("packages") or []
    if not pk or pk[0].get("price") != 0:
        raise DomainError("Le premier package doit être le Classic gratuit.")
    codes = set()
    for p in pk:
        for field in ("code", "name", "price", "monthly_quota", "compensation_cap"):
            if field not in p:
                raise DomainError(f"Package incomplet : {field} manquant.")
        if p["code"] in codes:
            raise DomainError("Code de package en double.")
        codes.add(p["code"])
        if int(p["monthly_quota"]) <= 0 or int(p["compensation_cap"]) < 0 or float(p["price"]) < 0:
            raise DomainError(f"Valeurs invalides pour le package {p['code']}.")
    if pk[0]["compensation_cap"] != 0:
        raise DomainError("Le package Classic ne peut pas donner droit à compensation (invariant 7).")
    prices = [float(p["price"]) for p in pk]
    if prices != sorted(prices):
        raise DomainError("Les packages doivent être classés du moins cher au plus cher.")
    if sorted(data.get("consumption_order") or []) != ["compensation", "direct_offers", "monthly"]:
        raise DomainError("L'ordre de consommation doit lister monthly, compensation et direct_offers.")
    if int(data["compensation"]["block_size"]) <= 0 or int(data["commercial_ratio"]["paid_per_active"]) <= 0:
        raise DomainError("Bloc de compensation et ratio doivent être positifs.")
    if not 0 < float(data["density"]["step_percent"]) <= 50:
        raise DomainError("Le pas de densité doit être compris entre 0 et 50 %.")
    for o in ("present_seconds", "response_seconds"):
        if not 10 <= int(data["offers"][o]) <= 3600:
            raise DomainError("Délais d'offre : entre 10 secondes et 1 heure.")
    for prod in data.get("direct_offers", {}).get("products", []):
        if int(prod.get("quantity") or 0) <= 0 or float(prod.get("price") or 0) <= 0 or not prod.get("code"):
            raise DomainError("Produit Direct Offers invalide (code, quantité et prix positifs).")
    return data


def ensure_default(actor=None):
    if Session.scalar(select(func.count()).select_from(RulesVersion)):
        return
    Session.add(RulesVersion(version=1, data=copy.deepcopy(DEFAULTS), active=True,
                             note="Grille officielle du référentiel (README §6.2, §29)"))
    Session.flush()


def current_version():
    rv = Session.scalar(select(RulesVersion).where(RulesVersion.active.is_(True)))
    if rv is None:
        ensure_default()
        rv = Session.scalar(select(RulesVersion).where(RulesVersion.active.is_(True)))
    return rv


def current():
    """Règles actives (dict). Les clés absentes d'une ancienne version prennent la valeur par défaut."""
    data = copy.deepcopy(DEFAULTS)
    _merge(data, current_version().data or {})
    return data


def version_number():
    return current_version().version


def by_version(number):
    rv = Session.scalar(select(RulesVersion).where(RulesVersion.version == number))
    data = copy.deepcopy(DEFAULTS)
    if rv:
        _merge(data, rv.data or {})
    return data


def _merge(base, override):
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v


def packages(data=None):
    return (data or current())["packages"]


def package(code, data=None):
    for p in packages(data):
        if p["code"] == code:
            return p
    return None


def next_package(code, data=None):
    pk = packages(data)
    for i, p in enumerate(pk):
        if p["code"] == code and i + 1 < len(pk):
            return pk[i + 1]
    return None


def is_max_package(code, data=None):
    pk = packages(data)
    return bool(pk) and pk[-1]["code"] == code


def publish(actor, raw_json, note):
    """Crée et active une nouvelle version (les anciennes restent consultables)."""
    from . import access
    access.require(access.can_configure(actor), "Seul un administrateur modifie les règles.")
    try:
        data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    except ValueError as exc:
        raise DomainError(f"JSON invalide : {exc}")
    if not isinstance(data, dict):
        raise DomainError("La configuration doit être un objet JSON.")
    merged = copy.deepcopy(DEFAULTS)
    _merge(merged, data)
    _validate(merged)
    if len((note or "").strip()) < 5:
        raise DomainError("Décrivez la modification.")
    old = current_version()
    old.active = False
    number = (Session.scalar(select(func.max(RulesVersion.version))) or 0) + 1
    rv = RulesVersion(version=number, data=merged, note=note.strip(), active=True, created_by_id=actor.id)
    Session.add(rv)
    Session.flush()
    audit(actor, "rules.published", "rules_version", rv.id, {"version": old.version}, {"version": number}, note)
    return rv


def versions():
    return Session.scalars(select(RulesVersion).order_by(RulesVersion.version.desc())).all()
