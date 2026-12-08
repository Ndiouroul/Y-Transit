"""Référentiel géographique (README §3) : hiérarchie territoriale, résolution des adresses, distances, durées.

Résolution d'un lieu : code de commune fourni par le partenaire, sinon coordonnées → commune / secteur dont le
centre est le plus proche dans son rayon. Les distances sont calculées à vol d'oiseau (haversine) puis corrigées
par un facteur de détour configurable ; aucune source de trafic n'est supposée (§13.5).
"""
import math

from sqlalchemy import func, select

from ..db import Session
from ..models import Commune, Department, DensityChange, Region, Sector
from ..utils import Conflict, DomainError, NotFound, utcnow
from . import access, rules
from .common import audit

SECTOR_KINDS = {"commercial": "Centre commercial", "residential": "Quartiers résidentiels",
                "peripheral": "Zone périphérique", "industrial": "Zone industrielle",
                "hard_access": "Zone à accès difficile", "high_activity": "Zone à forte activité"}


def haversine_km(lat1, lng1, lat2, lng2):
    if None in (lat1, lng1, lat2, lng2):
        return None
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def _float(value, field, lo, hi):
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise DomainError(f"{field} invalide.")
    if not lo <= number <= hi or math.isnan(number):
        raise DomainError(f"{field} hors limites.")
    return number


def coords(data):
    return _float(data.get("lat"), "Latitude", -90, 90), _float(data.get("lng"), "Longitude", -180, 180)


# ------------------------------------------------------------------ résolution
def resolve(place):
    """Retourne (commune, secteur) pour un lieu {commune_code?, lat?, lng?}. Lève si hors réseau."""
    lat, lng = coords(place)
    commune = None
    code = (place.get("commune_code") or "").strip().upper()
    if code:
        commune = Session.scalar(select(Commune).where(Commune.code == code, Commune.active.is_(True)))
        if not commune:
            raise DomainError(f"Commune inconnue ou non desservie : {code}.")
    elif lat is not None:
        best = None
        for c in Session.scalars(select(Commune).where(Commune.active.is_(True), Commune.center_lat.is_not(None))):
            d = haversine_km(lat, lng, c.center_lat, c.center_lng)
            if d is not None and d <= (c.radius_km or 5) and (best is None or d < best[0]):
                best = (d, c)
        commune = best[1] if best else None
    if not commune:
        raise DomainError("Adresse hors du réseau Y-Transit (commune ou coordonnées requises).")
    sector = None
    sector_id = place.get("sector_id")
    if sector_id:
        sector = Session.get(Sector, sector_id)
        if not sector or sector.commune_id != commune.id:
            raise DomainError("Secteur incompatible avec la commune.")
    elif lat is not None:
        best = None
        for s in commune.sectors:
            d = haversine_km(lat, lng, s.center_lat, s.center_lng)
            if d is not None and d <= (s.radius_km or 1.5) and (best is None or d < best[0]):
                best = (d, s)
        sector = best[1] if best else None
    return commune, sector


def point_of(place, commune):
    lat, lng = coords(place)
    if lat is None and commune is not None:
        lat, lng = commune.center_lat, commune.center_lng
    return lat, lng


def distance_km(a_lat, a_lng, b_lat, b_lng, data=None):
    d = haversine_km(a_lat, a_lng, b_lat, b_lng)
    if d is None:
        return None
    return round(d * float((data or rules.current())["routing"]["detour_factor"]), 2)


def delivery_type(pickup_commune, dropoff_commune):
    """§13.1 : intradépartementale, interdépartementale (même région) ou régionale (régions différentes)."""
    if pickup_commune.department_id == dropoff_commune.department_id:
        return "intra_department"
    a = Session.get(Department, pickup_commune.department_id)
    b = Session.get(Department, dropoff_commune.department_id)
    return "inter_department" if a.region_id == b.region_id else "regional"


def estimate_minutes(distance, transport="moto", sector=None, data=None):
    """Durée estimée : trajet + attentes + pénalité d'accessibilité du secteur (§13.5)."""
    data = data or rules.current()
    speed = float(data["transport"].get(transport, data["transport"]["moto"])["speed"])
    travel = (distance or 0) / max(speed, 1) * 60
    access_factor = float(getattr(sector, "accessibility_index", 1.0) or 1.0)
    waits = int(data["routing"]["pickup_wait_min"]) + int(data["routing"]["dropoff_wait_min"])
    return int(math.ceil(travel * access_factor + waits))


# ------------------------------------------------------------------ référentiel national (socle/senegal.py)
def ensure_senegal():
    """Charge les 14 régions, 46 départements et communes du Sénégal (codes partagés avec tous les projets).

    Idempotent : l'existant est conservé (réglages de régulation, coursiers, secteurs) ; seuls les éléments
    manquants sont créés, et une commune existante sans code officiel reçoit le sien s'il est libre."""
    from ..socle import senegal
    created = 0
    regions = {senegal.fold(r.name): r for r in Session.scalars(select(Region))}
    departments = {senegal.fold(d.name): d for d in Session.scalars(select(Department))}
    used_codes = set(Session.scalars(select(Commune.code)))
    for region_name, deps in senegal.REGIONS.items():
        region = regions.get(senegal.fold(region_name))
        if region is None:
            region = Region(name=region_name, country_code="SN")
            Session.add(region)
            Session.flush()
            regions[senegal.fold(region_name)] = region
            created += 1
        for dep_name, items in deps.items():
            dep = departments.get(senegal.fold(dep_name))
            if dep is None:
                dep = Department(region_id=region.id, name=dep_name)
                Session.add(dep)
                Session.flush()
                departments[senegal.fold(dep_name)] = dep
                created += 1
            existing = {senegal.fold(c.name): c for c in Session.scalars(select(Commune).where(
                Commune.department_id == dep.id))}
            for name, code in items:
                if senegal.fold(name) in existing or code in used_codes:
                    continue
                Session.add(Commune(department_id=dep.id, name=name, code=code))
                used_codes.add(code)
                created += 1
    Session.flush()
    return created


def territory_tree():
    """Référentiel actif pour les listes en cascade : [(région, [(département, [(nom, code)])])]."""
    out = []
    for r in Session.scalars(select(Region).order_by(Region.name)):
        deps = [(d.name, [(c.name, c.code) for c in d.communes if c.active]) for d in r.departments]
        out.append((r.name, [x for x in deps if x[1]]))
    return [x for x in out if x[1]]


# ------------------------------------------------------------------ administration du référentiel
def create_region(actor, name, country_code="SN"):
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'administration.")
    name = (name or "").strip()
    if len(name) < 2:
        raise DomainError("Nom de région requis.")
    if Session.scalar(select(Region).where(func.lower(Region.name) == name.lower())):
        raise Conflict("Cette région existe déjà.")
    r = Region(name=name[:120], country_code=(country_code or "SN")[:2].upper())
    Session.add(r)
    Session.flush()
    audit(actor, "geo.region_created", "region", r.id, after={"name": name})
    return r


def create_department(actor, region_id, name):
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'administration.")
    if not Session.get(Region, region_id or ""):
        raise NotFound("Région introuvable.")
    name = (name or "").strip()
    if len(name) < 2:
        raise DomainError("Nom de département requis.")
    if Session.scalar(select(Department).where(func.lower(Department.name) == name.lower())):
        raise Conflict("Ce département existe déjà.")
    d = Department(region_id=region_id, name=name[:120])
    Session.add(d)
    Session.flush()
    audit(actor, "geo.department_created", "department", d.id, after={"name": name})
    return d


def _commune_fields(c, form):
    def num(key, cast, lo, hi, default):
        raw = form.get(key)
        if raw in (None, ""):
            return default
        try:
            v = cast(raw)
        except (TypeError, ValueError):
            raise DomainError(f"Valeur invalide : {key}.")
        if not lo <= v <= hi:
            raise DomainError(f"Valeur hors limites : {key}.")
        return v
    c.population_estimate = num("population_estimate", int, 0, 50_000_000, c.population_estimate or 0)
    c.area_km2 = num("area_km2", float, 0, 1_000_000, c.area_km2 or 0)
    c.center_lat = _float(form.get("center_lat"), "Latitude", -90, 90) if form.get("center_lat") else c.center_lat
    c.center_lng = _float(form.get("center_lng"), "Longitude", -180, 180) if form.get("center_lng") else c.center_lng
    c.radius_km = num("radius_km", float, 0.2, 200, c.radius_km or 5)
    c.relay_lat = _float(form.get("relay_lat"), "Latitude", -90, 90) if form.get("relay_lat") else c.relay_lat
    c.relay_lng = _float(form.get("relay_lng"), "Longitude", -180, 180) if form.get("relay_lng") else c.relay_lng
    if form.get("relay_address") is not None:
        c.relay_address = (form.get("relay_address") or "")[:200]


def create_commune(actor, department_id, form):
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'administration.")
    if not Session.get(Department, department_id or ""):
        raise NotFound("Département introuvable.")
    name = (form.get("name") or "").strip()
    code = (form.get("code") or "").strip().upper()
    if len(name) < 2 or not code.replace("-", "").isalnum() or len(code) > 20:
        raise DomainError("Nom et code (lettres, chiffres, tirets) requis.")
    if Session.scalar(select(Commune).where(Commune.code == code)):
        raise Conflict("Ce code de commune est déjà utilisé.")
    try:
        limit = int(form.get("density_limit") or 10)
    except ValueError:
        raise DomainError("Densité invalide.")
    if not 1 <= limit <= 10000:
        raise DomainError("Densité de référence entre 1 et 10 000 coursiers.")
    c = Commune(department_id=department_id, name=name[:120], code=code, density_limit=limit)
    _commune_fields(c, form)
    Session.add(c)
    Session.flush()
    audit(actor, "geo.commune_created", "commune", c.id, after={"name": name, "code": code, "density": limit})
    return c


def set_recruitment(actor, commune_id, open_, reason=""):
    """Ouverture / fermeture du recrutement des coursiers dans une commune (régulation)."""
    access.require(access.can_regulate(actor), "Réservé aux responsables de la régulation.")
    c = Session.get(Commune, commune_id or "")
    if not c:
        raise NotFound("Commune introuvable.")
    access.require_commune(actor, c.id)
    c.recruitment_open = bool(open_)
    audit(actor, "commune.recruitment_toggled", "commune", c.id, after={"open": c.recruitment_open}, reason=reason)
    return c


def update_commune(actor, commune_id, form):
    c = Session.get(Commune, commune_id or "")
    if not c:
        raise NotFound("Commune introuvable.")
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'administration.")
    before = {"population": c.population_estimate, "radius": c.radius_km}
    _commune_fields(c, form)
    audit(actor, "geo.commune_updated", "commune", c.id, before,
          {"population": c.population_estimate, "radius": c.radius_km})
    return c


def create_sector(actor, commune_id, form):
    c = Session.get(Commune, commune_id or "")
    if not c:
        raise NotFound("Commune introuvable.")
    access.require(access.can_operate(actor) and access.covers_commune(actor, c.id), "Hors de votre périmètre.")
    name = (form.get("name") or "").strip()
    if len(name) < 2:
        raise DomainError("Nom de secteur requis.")
    if form.get("kind") not in SECTOR_KINDS:
        raise DomainError("Type de secteur invalide.")
    if any(s.name.lower() == name.lower() for s in c.sectors):
        raise Conflict("Ce secteur existe déjà dans la commune.")
    try:
        acc = float(form.get("accessibility_index") or 1)
        act = float(form.get("activity_index") or 1)
        radius = float(form.get("radius_km") or 1.5)
    except ValueError:
        raise DomainError("Indices invalides.")
    if not (0.5 <= acc <= 5 and 0 <= act <= 10 and 0.1 <= radius <= 50):
        raise DomainError("Indices hors limites.")
    s = Sector(commune_id=c.id, name=name[:120], kind=form["kind"], accessibility_index=acc, activity_index=act,
               radius_km=radius, center_lat=_float(form.get("center_lat"), "Latitude", -90, 90),
               center_lng=_float(form.get("center_lng"), "Longitude", -180, 180))
    Session.add(s)
    Session.flush()
    audit(actor, "geo.sector_created", "sector", s.id, after={"commune": c.id, "name": name})
    return s


def apply_density_increase(commune, actor_id, reason, demand_data, decision_id=None):
    """Augmentation de densité d'un pas configurable (+5 %), arrondi explicite (au supérieur, au moins +1)."""
    data = rules.current()
    pct = float(data["density"]["step_percent"])
    previous = commune.density_limit
    raw = previous * (1 + pct / 100)
    new = math.ceil(raw) if data["density"].get("rounding", "ceil") == "ceil" else round(raw)
    new = max(new, previous + 1)
    commune.density_limit = new
    change = DensityChange(commune_id=commune.id, previous_limit=previous, new_limit=new, percent=pct,
                           reason=reason, demand_data=demand_data, decision_id=decision_id, approved_by_id=actor_id)
    Session.add(change)
    Session.flush()
    from .common import emit
    emit("density.increased", commune.id, commune_id=commune.id, previous=previous, new=new, percent=pct)
    audit(actor_id, "regulation.density_increased", "commune", commune.id, {"density": previous}, {"density": new},
          reason)
    return change


def tree():
    return Session.scalars(select(Region).order_by(Region.name)).all()


def communes(user=None):
    q = select(Commune).order_by(Commune.name)
    scope = access.commune_ids_in_scope(user) if user else None
    if scope is not None:
        q = q.where(Commune.id.in_(scope or {""}))
    return Session.scalars(q).all()


def touch(commune):
    commune.updated_at = utcnow() if hasattr(commune, "updated_at") else None
