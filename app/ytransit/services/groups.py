"""Groupes territoriaux et responsables (README §3.4, §5).

- un groupe est rattaché à une commune et couvre un ou plusieurs secteurs ; plusieurs groupes peuvent couvrir
  une même zone si la demande le justifie ;
- le responsable est le premier coursier dont la recommandation a effectivement conduit à la création du groupe ;
- le responsable est un interlocuteur : aucune priorité, aucun pouvoir sur les quotas ni sur la distribution.
"""
from sqlalchemy import func, select

from ..db import Session
from ..models import Commune, Courier, CourierGroup, GroupSector, Incident, Sector
from ..utils import Conflict, DomainError, NotFound
from . import access
from .common import audit, emit, notify, notify_many


def get(group_id):
    g = Session.get(CourierGroup, group_id or "")
    if not g:
        raise NotFound("Groupe introuvable.")
    return g


def members(group):
    return Session.scalars(select(Courier).where(Courier.group_id == group.id).order_by(Courier.joined_at)).all()


def member_count(group_id):
    return Session.scalar(select(func.count()).select_from(Courier).where(
        Courier.group_id == group_id, Courier.verification_status == "verified")) or 0


def create(actor, commune_id, name, sector_ids, max_members=15, reason=""):
    """Création manuelle par l'exploitation, justifiée (§5.1 : pas de groupe artificiel)."""
    commune = Session.get(Commune, commune_id or "")
    if not commune:
        raise NotFound("Commune introuvable.")
    access.require(access.can_operate(actor) and access.covers_commune(actor, commune.id), "Hors de votre périmètre.")
    if len((reason or "").strip()) < 10:
        raise DomainError("Justifiez la création du groupe (demande, capacité, secteurs à couvrir).")
    group = _new_group(commune, name, sector_ids, max_members)
    audit(actor, "group.created", "group", group.id, after={"commune": commune.id, "name": group.name}, reason=reason)
    return group


def _new_group(commune, name, sector_ids, max_members=15, recommendation_id=None):
    name = (name or "").strip() or f"{commune.name} — groupe {_count_in(commune.id) + 1}"
    if Session.scalar(select(CourierGroup.id).where(CourierGroup.commune_id == commune.id,
                                                    func.lower(CourierGroup.name) == name.lower())):
        raise Conflict("Un groupe porte déjà ce nom dans la commune.")
    try:
        max_members = int(max_members or 15)
    except ValueError:
        raise DomainError("Taille maximale invalide.")
    if not 2 <= max_members <= 100:
        raise DomainError("Taille maximale entre 2 et 100 coursiers.")
    group = CourierGroup(commune_id=commune.id, name=name[:120], max_members=max_members,
                         created_from_recommendation_id=recommendation_id)
    Session.add(group)
    Session.flush()
    set_sectors(group, sector_ids or [s.id for s in commune.sectors])
    emit("group.created", group.id, group_id=group.id, commune_id=commune.id)
    return group


def _count_in(commune_id):
    return Session.scalar(select(func.count()).select_from(CourierGroup).where(
        CourierGroup.commune_id == commune_id)) or 0


def set_sectors(group, sector_ids):
    valid = {s.id for s in Session.scalars(select(Sector).where(Sector.commune_id == group.commune_id))}
    sector_ids = [s for s in sector_ids if s]
    if any(s not in valid for s in sector_ids):
        raise DomainError("Secteur hors de la commune du groupe.")
    for gs in list(group.sectors):
        if gs.sector_id not in sector_ids:
            Session.delete(gs)
    have = {gs.sector_id for gs in group.sectors}
    for sid in sector_ids:
        if sid not in have:
            Session.add(GroupSector(group_id=group.id, sector_id=sid))
    Session.flush()
    Session.expire(group, ["sectors"])


def update(actor, group_id, form):
    group = access.require_group(actor, group_id)
    access.require(access.can_operate(actor), "Réservé à l'exploitation.")
    before = {"status": group.status, "max": group.max_members}
    if form.get("status") in ("active", "frozen", "closed"):
        if form["status"] == "closed" and member_count(group.id):
            raise DomainError("Réaffectez d'abord les membres avant de fermer le groupe.")
        group.status = form["status"]
    if form.get("max_members"):
        try:
            group.max_members = max(2, min(100, int(form["max_members"])))
        except ValueError:
            raise DomainError("Taille maximale invalide.")
    if hasattr(form, "getlist"):
        set_sectors(group, form.getlist("sectors"))
    audit(actor, "group.updated", "group", group.id, before, {"status": group.status, "max": group.max_members},
          form.get("reason", ""))
    return group


def assign(actor, courier_id, group_id, reason):
    """Réaffectation d'un coursier (même commune) par l'exploitation."""
    courier = Session.get(Courier, courier_id or "")
    group = access.require_group(actor, group_id)
    if not courier or courier.commune_id != group.commune_id:
        raise DomainError("Le coursier doit appartenir à la commune du groupe.")
    access.require(access.can_operate(actor), "Réservé à l'exploitation.")
    if group.status != "active":
        raise DomainError("Ce groupe n'accepte pas de nouveaux membres.")
    if member_count(group.id) >= group.max_members:
        raise DomainError("Groupe complet.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    old = courier.group_id
    if old and old != group.id:
        _leave(courier)
    courier.group_id = group.id
    audit(actor, "group.member_assigned", "courier", courier.id, {"group": old}, {"group": group.id}, reason)
    return courier


def _leave(courier):
    old = Session.get(CourierGroup, courier.group_id) if courier.group_id else None
    if old and old.leader_courier_id == courier.id:
        old.leader_courier_id = None  # le responsable quitte le groupe : désignation à revoir
        emit("group.leader_vacant", old.id, group_id=old.id)


def change_leader(actor, group_id, courier_id, reason):
    group = access.require_group(actor, group_id)
    access.require(access.has_role(actor, "admin", "ops_manager"), "Changement de responsable : exploitation.")
    courier = Session.get(Courier, courier_id or "")
    if not courier or courier.group_id != group.id or courier.verification_status != "verified":
        raise DomainError("Le responsable doit être un membre vérifié du groupe.")
    if len((reason or "").strip()) < 10:
        raise DomainError("Motif obligatoire (changement de responsable).")
    before = group.leader_courier_id
    group.leader_courier_id = courier.id
    audit(actor, "group.leader_changed", "group", group.id, {"leader": before}, {"leader": courier.id}, reason)
    notify(courier.user_id, "group", "Vous êtes responsable de groupe",
           f"Vous êtes l'interlocuteur opérationnel de {group.name}.", link="/coursier/groupe")
    return group


def place_new_courier(courier, actor=None):
    """Affectation d'un coursier nouvellement vérifié.

    - recommandé par un coursier de la même commune dont la recommandation crée un nouveau groupe (aucun groupe
      actif avec de la place) : le recommandant devient responsable du groupe créé (§5.2) ;
    - sinon : groupe actif de la commune couvrant ses secteurs, le moins chargé ;
    - sinon : création d'un groupe (responsable désigné plus tard par l'exploitation).
    """
    commune = Session.get(Commune, courier.commune_id)
    my_sectors = {s.sector_id for s in courier.sectors}
    candidates = []
    for g in Session.scalars(select(CourierGroup).where(CourierGroup.commune_id == commune.id,
                                                        CourierGroup.status == "active")):
        count = member_count(g.id)
        if count >= g.max_members:
            continue
        overlap = len(my_sectors & {gs.sector_id for gs in g.sectors}) if my_sectors else 1
        candidates.append((-overlap, count, g.created_at, g))
    if candidates:
        candidates.sort(key=lambda t: (t[0], t[1], t[2]))
        courier.group_id = candidates[0][3].id
        return candidates[0][3]
    recommender = Session.get(Courier, courier.recommended_by_id) if courier.recommended_by_id else None
    from ..models import Recommendation
    rec = Session.scalar(select(Recommendation).where(Recommendation.candidate_user_id == courier.user_id)) \
        if recommender else None
    group = _new_group(commune, None, list(my_sectors), recommendation_id=rec.id if rec else None)
    courier.group_id = group.id
    if recommender and recommender.commune_id == commune.id and recommender.verification_status == "verified":
        if recommender.group_id and recommender.group_id != group.id:
            _leave(recommender)
        recommender.group_id = group.id
        group.leader_courier_id = recommender.id
        notify(recommender.user_id, "group", "Vous êtes responsable d'un nouveau groupe",
               f"Votre recommandation a conduit à la création de {group.name}.", link="/coursier/groupe")
        audit(actor, "group.leader_designated", "group", group.id, after={"leader": recommender.id},
              reason="Recommandation à l'origine de la création du groupe (§5.2)")
    return group


def report_problem(leader_courier, description, kind="operational"):
    """Le responsable (ou tout membre) signale une difficulté opérationnelle ou territoriale (§5.3)."""
    if not leader_courier.group_id:
        raise DomainError("Vous n'appartenez à aucun groupe.")
    if len((description or "").strip()) < 10:
        raise DomainError("Décrivez la difficulté (10 caractères minimum).")
    if kind not in ("operational", "communication", "security", "business"):
        kind = "operational"
    inc = Incident(kind=kind, code="group.report", description=description.strip()[:2000],
                   courier_id=leader_courier.id, group_id=leader_courier.group_id, reported_by_type="courier",
                   reported_by_id=leader_courier.id)
    Session.add(inc)
    Session.flush()
    from ..models import RoleAssignment, User
    staff = Session.scalars(select(User.id).join(RoleAssignment, RoleAssignment.user_id == User.id).where(
        RoleAssignment.active.is_(True), RoleAssignment.role.in_(("ops_manager", "admin")))).all()
    notify_many(staff, "incident", "Signalement d'un groupe", description.strip()[:200], link="/gestion/qualite")
    return inc


def list_groups(user, commune_id=None):
    q = select(CourierGroup).order_by(CourierGroup.commune_id, CourierGroup.name)
    scope = access.commune_ids_in_scope(user) if user else None
    if scope is not None:
        q = q.where(CourierGroup.commune_id.in_(scope or {""}))
    if commune_id:
        q = q.where(CourierGroup.commune_id == commune_id)
    return Session.scalars(q).all()


def leader_view(group):
    """Vue du responsable : membres et états opérationnels, sans données privées (§5.4)."""
    out = []
    for c in members(group):
        out.append({"number": c.number, "name": (c.user.first_name or c.user.pseudo or "")[:40],
                    "status": c.status, "transport": c.transport_type, "is_leader": c.id == group.leader_courier_id})
    return out
