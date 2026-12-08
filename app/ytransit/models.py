"""Modèle de données opérationnel de Y-Transit (README §19).

Conventions :
- identifiants texte préfixés, lisibles dans les journaux ;
- montants en Numeric(14, 2) FCFA ; distances en km, durées en minutes ;
- dates naïves en UTC ;
- aucune suppression des données métier : on change d'état, on enregistre un mouvement compensatoire.

Les registres (quotas, compensations, Direct Offers) sont des journaux de mouvements : le solde est toujours
la somme des mouvements, jamais un compteur modifié en place (README §20).
Les tables de la comptabilité (service indépendant) sont dans ``accounting/models.py``.
"""
from decimal import Decimal

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text,
                        UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .utils import new_id, utcnow

MONEY = Numeric(14, 2)
ZERO = Decimal("0")


def pk(prefix):
    return mapped_column(String(32), primary_key=True, default=lambda: new_id(prefix))


def created():
    return mapped_column(DateTime, default=utcnow, nullable=False)


def fk(target, nullable=True, index=True):
    return mapped_column(String(32), ForeignKey(target), nullable=nullable, index=index)


# =========================================================================== identité (Cons §4.1)
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk("u_")
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    email_verified_at = mapped_column(DateTime, nullable=True)
    pseudo: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # pending_activation | active_incomplete | active | suspended | disabled | closed
    state: Mapped[str] = mapped_column(String(24), default="pending_activation", index=True)
    state_reason: Mapped[str] = mapped_column(Text, default="")
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False)
    # Compte de l'administrateur système « dashwood » : créé au bootstrap, protégé, invisible (socle/sysaccount).
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    first_name: Mapped[str] = mapped_column(String(80), default="")
    last_name: Mapped[str] = mapped_column(String(80), default="")
    phone: Mapped[str] = mapped_column(String(30), default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()
    last_seen_at = mapped_column(DateTime, nullable=True)
    language: Mapped[str] = mapped_column(String(5), default="fr")  # readme_cons §33
    timezone: Mapped[str] = mapped_column(String(40), default="Africa/Dakar")

    roles = relationship("RoleAssignment", back_populates="user", foreign_keys="RoleAssignment.user_id",
                         lazy="selectin")
    courier = relationship("Courier", back_populates="user", uselist=False, lazy="selectin")

    @property
    def display_name(self):
        name = f"{self.first_name} {self.last_name}".strip()
        from .socle import sysaccount
        return sysaccount.display_name(self, name or self.pseudo or self.email.split("@")[0])


class ActivationToken(Base):
    __tablename__ = "account_tokens"
    id: Mapped[str] = pk("tok_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    purpose: Mapped[str] = mapped_column(String(16))  # activation | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at = mapped_column(DateTime, nullable=False)
    used_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class LoginSession(Base):
    """Appareils connectés (Cons §4.1) : chaque connexion est révocable par l'utilisateur."""
    __tablename__ = "login_sessions"
    id: Mapped[str] = pk("ses_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    user_agent: Mapped[str] = mapped_column(String(200), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at = created()
    last_seen_at = mapped_column(DateTime, default=utcnow)
    revoked_at = mapped_column(DateTime, nullable=True)


class RoleAssignment(Base):
    """Rôle d'exploitation, éventuellement limité à un territoire (README §21.2)."""
    __tablename__ = "user_roles"
    id: Mapped[str] = pk("ra_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    # admin | ops_manager | territorial_manager | accountant | support
    role: Mapped[str] = mapped_column(String(24))
    scope_type: Mapped[str] = mapped_column(String(12), default="global")  # global | department | commune
    scope_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    granted_by_id: Mapped[str | None] = fk("users.id")
    expires_at = mapped_column(DateTime, nullable=True)  # rôle temporaire (readme_cons §21)
    created_at = created()
    user = relationship("User", back_populates="roles", foreign_keys=[user_id])


# =========================================================================== territoire (§3)
class Region(Base):
    __tablename__ = "regions"
    id: Mapped[str] = pk("reg_")
    name: Mapped[str] = mapped_column(String(120), unique=True)
    country_code: Mapped[str] = mapped_column(String(2), default="SN")
    created_at = created()
    departments = relationship("Department", back_populates="region", order_by="Department.name")


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[str] = pk("dep_")
    region_id: Mapped[str] = fk("regions.id", nullable=False)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    created_at = created()
    region = relationship("Region", back_populates="departments")
    communes = relationship("Commune", back_populates="department", order_by="Commune.name")


class Commune(Base):
    """Unité fondamentale de régulation (§3.2)."""
    __tablename__ = "communes"
    __table_args__ = (UniqueConstraint("department_id", "name"),)
    id: Mapped[str] = pk("com_")
    department_id: Mapped[str] = fk("departments.id", nullable=False)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(20), unique=True)  # code utilisé par les partenaires
    population_estimate: Mapped[int] = mapped_column(Integer, default=0)
    area_km2: Mapped[float] = mapped_column(Float, default=0)
    center_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    center_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    radius_km: Mapped[float] = mapped_column(Float, default=5)
    geometry: Mapped[dict] = mapped_column(JSON, default=dict)  # GeoJSON facultatif
    density_limit: Mapped[int] = mapped_column(Integer, default=10)  # coursiers actifs autorisés
    operational_capacity: Mapped[int] = mapped_column(Integer, default=0)  # offres/mois estimées
    demand_index: Mapped[float] = mapped_column(Float, default=0)
    saturation_index: Mapped[float] = mapped_column(Float, default=0)
    recruitment_open: Mapped[bool] = mapped_column(Boolean, default=False)
    direct_offers_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    relay_lat: Mapped[float | None] = mapped_column(Float, nullable=True)  # point de relais
    relay_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    relay_address: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at = created()
    department = relationship("Department", back_populates="communes")
    sectors = relationship("Sector", back_populates="commune", order_by="Sector.name")


class Sector(Base):
    """Secteur opérationnel interne à une commune (§3.3)."""
    __tablename__ = "sectors"
    __table_args__ = (UniqueConstraint("commune_id", "name"),)
    id: Mapped[str] = pk("sec_")
    commune_id: Mapped[str] = fk("communes.id", nullable=False)
    name: Mapped[str] = mapped_column(String(120))
    # commercial | residential | peripheral | industrial | hard_access | high_activity
    kind: Mapped[str] = mapped_column(String(16), default="residential")
    center_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    center_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    radius_km: Mapped[float] = mapped_column(Float, default=1.5)
    geometry: Mapped[dict] = mapped_column(JSON, default=dict)
    accessibility_index: Mapped[float] = mapped_column(Float, default=1.0)  # 1 = normal, >1 = plus lent
    activity_index: Mapped[float] = mapped_column(Float, default=1.0)
    created_at = created()
    commune = relationship("Commune", back_populates="sectors")


class DensityChange(Base):
    """Historique des augmentations de densité (§3.6)."""
    __tablename__ = "density_changes"
    id: Mapped[str] = pk("dc_")
    commune_id: Mapped[str] = fk("communes.id", nullable=False)
    previous_limit: Mapped[int] = mapped_column(Integer)
    new_limit: Mapped[int] = mapped_column(Integer)
    percent: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(Text)
    demand_data: Mapped[dict] = mapped_column(JSON, default=dict)
    decision_id: Mapped[str | None] = fk("regulation_decisions.id")
    approved_by_id: Mapped[str | None] = fk("users.id")
    created_at = created()


# =========================================================================== coursiers et groupes (§4, §5)
class CourierGroup(Base):
    __tablename__ = "courier_groups"
    id: Mapped[str] = pk("grp_")
    commune_id: Mapped[str] = fk("communes.id", nullable=False)
    name: Mapped[str] = mapped_column(String(120))
    leader_courier_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | frozen | closed
    max_members: Mapped[int] = mapped_column(Integer, default=15)
    operational_capacity: Mapped[int] = mapped_column(Integer, default=0)
    commercial_capacity: Mapped[int] = mapped_column(Integer, default=0)
    health_index: Mapped[float] = mapped_column(Float, default=0)
    health_label: Mapped[str] = mapped_column(String(32), default="")
    health_details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_from_recommendation_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at = created()
    commune = relationship("Commune")
    sectors = relationship("GroupSector", back_populates="group", lazy="selectin")


class GroupSector(Base):
    __tablename__ = "group_sectors"
    __table_args__ = (UniqueConstraint("group_id", "sector_id"),)
    id: Mapped[str] = pk("gs_")
    group_id: Mapped[str] = fk("courier_groups.id", nullable=False)
    sector_id: Mapped[str] = fk("sectors.id", nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(12), default="active")
    group = relationship("CourierGroup", back_populates="sectors")
    sector = relationship("Sector")


class Courier(Base):
    """Profil du coursier (§4.1). Les données sensibles ne sont exposées qu'aux rôles autorisés."""
    __tablename__ = "couriers"
    id: Mapped[str] = pk("cr_")
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), unique=True)
    number: Mapped[str] = mapped_column(String(24), unique=True)
    # pending | verified | rejected
    verification_status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    verification_note: Mapped[str] = mapped_column(Text, default="")
    transport_type: Mapped[str] = mapped_column(String(12), default="moto")  # foot|bicycle|moto|car|van
    max_load_kg: Mapped[float] = mapped_column(Float, default=20)
    commune_id: Mapped[str] = fk("communes.id", nullable=False)
    group_id: Mapped[str | None] = fk("courier_groups.id")
    # AVAILABLE | OFFER_PENDING | ON_DELIVERY | UNAVAILABLE | QUOTA_EXHAUSTED | SUSPENDED | INACTIVE (§4.2)
    status: Mapped[str] = mapped_column(String(16), default="INACTIVE", index=True)
    status_changed_at = mapped_column(DateTime, default=utcnow)
    performance_score: Mapped[float] = mapped_column(Float, default=0.7)
    reliability: Mapped[dict] = mapped_column(JSON, default=dict)
    trust_level: Mapped[str] = mapped_column(String(12), default="new")  # new | standard | trusted | watch
    last_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_position_at = mapped_column(DateTime, nullable=True)
    integration_until = mapped_column(Date, nullable=True)
    recommended_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    documents: Mapped[dict] = mapped_column(JSON, default=dict)  # {kind: storage_key}
    # Analyse des pièces par l'IA de Y-GPU (proposition d'aide à la vérification, jamais une décision) : socle.ai_review
    ai_review: Mapped[dict] = mapped_column(JSON, default=dict)
    public_bio: Mapped[str] = mapped_column(String(280), default="")
    # Niveau « papiers » : pièce d'identité (+ permis et carte grise si motorisé) vérifiés par l'exploitation.
    # Sans cette vérification, le coursier (photo seule) ne reçoit que des livraisons de petite valeur.
    papers_verified_at = mapped_column(DateTime, nullable=True)
    papers_note: Mapped[str] = mapped_column(Text, default="")
    joined_at = created()
    user = relationship("User", back_populates="courier")
    commune = relationship("Commune")
    group = relationship("CourierGroup", foreign_keys=[group_id])
    sectors = relationship("CourierSector", back_populates="courier", lazy="selectin")
    experiences = relationship("CourierExperience", order_by="CourierExperience.start_year.desc()", lazy="selectin",
                               cascade="all, delete-orphan")
    trainings = relationship("CourierTraining", order_by="CourierTraining.year.desc()", lazy="selectin",
                             cascade="all, delete-orphan")


class CourierExperience(Base):
    """Expérience déclarée par le coursier (entreprise, à son compte, domaine, années) : enrichit son profil."""
    __tablename__ = "courier_experiences"
    id: Mapped[str] = pk("cex_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    title: Mapped[str] = mapped_column(String(120))  # poste ou activité
    organization: Mapped[str] = mapped_column(String(120), default="")  # vide si à son compte
    self_employed: Mapped[bool] = mapped_column(Boolean, default=False)
    domain: Mapped[str] = mapped_column(String(120), default="")
    start_year: Mapped[int] = mapped_column(Integer)
    end_year: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = en cours
    description: Mapped[str] = mapped_column(String(500), default="")
    created_at = created()


class CourierTraining(Base):
    """Formation déclarée par le coursier (intitulé, école ou université, domaine, année)."""
    __tablename__ = "courier_trainings"
    id: Mapped[str] = pk("ctr_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    title: Mapped[str] = mapped_column(String(120))
    school: Mapped[str] = mapped_column(String(120), default="")
    domain: Mapped[str] = mapped_column(String(120), default="")
    year: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(500), default="")
    created_at = created()


class CourierSector(Base):
    __tablename__ = "courier_sectors"
    __table_args__ = (UniqueConstraint("courier_id", "sector_id"),)
    id: Mapped[str] = pk("cs_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    sector_id: Mapped[str] = fk("sectors.id", nullable=False)
    courier = relationship("Courier", back_populates="sectors")
    sector = relationship("Sector")


class AvailabilityPeriod(Base):
    """Historique des états (§4.3, CourierAvailabilityHistory) : base de la simulation contrefactuelle."""
    __tablename__ = "courier_availability_history"
    id: Mapped[str] = pk("av_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    previous_status: Mapped[str] = mapped_column(String(16))
    new_status: Mapped[str] = mapped_column(String(16), index=True)
    start_at = mapped_column(DateTime, nullable=False, index=True)
    end_at = mapped_column(DateTime, nullable=True)
    reason: Mapped[str] = mapped_column(String(255), default="")
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


# =========================================================================== règles commerciales versionnées (§6.2, §29)
class RulesVersion(Base):
    """Configuration commerciale et opérationnelle versionnée. Une seule version active à la fois."""
    __tablename__ = "rules_versions"
    id: Mapped[str] = pk("rv_")
    version: Mapped[int] = mapped_column(Integer, unique=True)
    data: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_by_id: Mapped[str | None] = fk("users.id")
    created_at = created()


class PackageSubscription(Base):
    """Souscription d'un coursier à un package pour un cycle (§6.4). Conserve la version des règles."""
    __tablename__ = "package_subscriptions"
    id: Mapped[str] = pk("sub_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    package_code: Mapped[str] = mapped_column(String(16))
    rules_version: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(MONEY)
    monthly_quota: Mapped[int] = mapped_column(Integer)
    compensation_cap: Mapped[int] = mapped_column(Integer)
    period_start = mapped_column(Date, nullable=False)
    period_end = mapped_column(Date, nullable=False)  # inclus
    # pending_payment | active | ended | cancelled | suspended | replaced
    status: Mapped[str] = mapped_column(String(16), default="pending_payment", index=True)
    payment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    upgrade_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    replaced_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    closed_reason: Mapped[str] = mapped_column(String(255), default="")
    compensation_evaluated: Mapped[bool] = mapped_column(Boolean, default=False)
    activated_at = mapped_column(DateTime, nullable=True)
    created_at = created()
    courier = relationship("Courier")


class QuotaMovement(Base):
    """Registre des quotas mensuels (QuotaLedger) : grant (+), consume (−), expire (−), adjust (±)."""
    __tablename__ = "quota_ledger"
    id: Mapped[str] = pk("qm_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    subscription_id: Mapped[str] = fk("package_subscriptions.id", nullable=False)
    movement_type: Mapped[str] = mapped_column(String(12))
    quantity: Mapped[int] = mapped_column(Integer)
    reference: Mapped[str] = mapped_column(String(80), unique=True)  # idempotence
    reason: Mapped[str] = mapped_column(String(255), default="")
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at = created()


class CompensationSimulation(Base):
    """Simulation contrefactuelle reproductible (§7.5)."""
    __tablename__ = "compensation_simulations"
    id: Mapped[str] = pk("sim_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    subscription_id: Mapped[str] = mapped_column(String(32), ForeignKey("package_subscriptions.id"), unique=True)
    period_start = mapped_column(Date)
    period_end = mapped_column(Date)
    contractual_quota: Mapped[int] = mapped_column(Integer)
    actual_offers: Mapped[int] = mapped_column(Integer)
    missed_unavailable: Mapped[float] = mapped_column(Float)  # I
    missed_suspended: Mapped[float] = mapped_column(Float)  # suspension (cas D)
    missed_ineligible: Mapped[float] = mapped_column(Float)  # inéligibilité propre (cas E)
    demand_shortfall: Mapped[int] = mapped_column(Integer)
    compensation_cap: Mapped[int] = mapped_column(Integer)
    calculated_compensation: Mapped[int] = mapped_column(Integer)
    case: Mapped[str] = mapped_column(String(2))  # A | B | C | D | E
    inputs: Mapped[dict] = mapped_column(JSON, default=dict)
    simulation_version: Mapped[str] = mapped_column(String(12))
    rules_version: Mapped[int] = mapped_column(Integer)
    created_at = created()


class CompensationRight(Base):
    """Droit à compensation (CompensationLedger, §7.7) — registre distinct, jamais supprimé."""
    __tablename__ = "compensation_rights"
    id: Mapped[str] = pk("cmp_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    subscription_id: Mapped[str] = fk("package_subscriptions.id", nullable=False)
    simulation_id: Mapped[str] = fk("compensation_simulations.id", nullable=False)
    potential_amount: Mapped[int] = mapped_column(Integer)
    # pending (aucun bloc) | active (bloc ouvert) | exhausted | expired
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    expires_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class CompensationMovement(Base):
    """Mouvements des compensations : block_granted (+5), consume (−1), expire (−n), adjust."""
    __tablename__ = "compensation_ledger"
    id: Mapped[str] = pk("cpm_")
    right_id: Mapped[str] = fk("compensation_rights.id", nullable=False)
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    movement_type: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[int] = mapped_column(Integer)
    reference: Mapped[str] = mapped_column(String(80), unique=True)
    reason: Mapped[str] = mapped_column(String(255), default="")
    decision_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at = created()


class DirectOffersAccount(Base):
    """Compte de crédits prépayés sans expiration (§11)."""
    __tablename__ = "direct_offers_accounts"
    id: Mapped[str] = pk("doa_")
    courier_id: Mapped[str] = mapped_column(String(32), ForeignKey("couriers.id"), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="active")
    created_at = created()


class DirectOffersTransaction(Base):
    """purchase (+), consume (−), refund (−), adjust (±). Le montant payé est conservé par achat."""
    __tablename__ = "direct_offers_transactions"
    id: Mapped[str] = pk("dot_")
    account_id: Mapped[str] = fk("direct_offers_accounts.id", nullable=False)
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(12))
    quantity: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(MONEY, default=ZERO)
    unit_price: Mapped[Decimal] = mapped_column(MONEY, default=ZERO)
    reference: Mapped[str] = mapped_column(String(80), unique=True)
    reason: Mapped[str] = mapped_column(String(255), default="")
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at = created()


class Payment(Base):
    """Paiement d'un coursier (package, Direct Offers) — §20.4."""
    __tablename__ = "payments"
    id: Mapped[str] = pk("pay_")
    reference: Mapped[str] = mapped_column(String(24), unique=True)
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    purpose: Mapped[str] = mapped_column(String(16))  # subscription | direct_offers
    target_id: Mapped[str] = mapped_column(String(32))  # souscription ou produit
    quantity: Mapped[int] = mapped_column(Integer, default=0)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[str] = mapped_column(String(16))  # wave | orange_money | cash
    provider_reference: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    # initiated | under_review | confirmed | failed | cancelled | refunded
    status: Mapped[str] = mapped_column(String(16), default="initiated", index=True)
    recorded_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confirmed_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confirmation_source: Mapped[str] = mapped_column(String(16), default="")  # webhook | manual
    confirmed_at = mapped_column(DateTime, nullable=True)
    refunded_amount: Mapped[Decimal] = mapped_column(MONEY, default=ZERO)
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()
    courier = relationship("Courier")


class UpgradeProposal(Base):
    """Autorisation commerciale d'accès à un package supérieur (§9.4)."""
    __tablename__ = "upgrade_proposals"
    id: Mapped[str] = pk("upg_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    from_package: Mapped[str] = mapped_column(String(16))
    to_package: Mapped[str] = mapped_column(String(16))
    # eligible | proposed | accepted | activated | refused | suspended | expired
    status: Mapped[str] = mapped_column(String(12), default="proposed", index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    decision_id: Mapped[str | None] = fk("regulation_decisions.id")
    expires_at = mapped_column(DateTime, nullable=True)
    responded_at = mapped_column(DateTime, nullable=True)
    created_at = created()
    courier = relationship("Courier")


# =========================================================================== partenaires (§2.1, §17)
class Partner(Base):
    __tablename__ = "partners"
    id: Mapped[str] = pk("ptn_")
    name: Mapped[str] = mapped_column(String(120), unique=True)
    client_id: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    secret_hash: Mapped[str] = mapped_column(String(64))
    secret_hint: Mapped[str] = mapped_column(String(8), default="")
    permissions: Mapped[list] = mapped_column(JSON, default=list)
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, default=120)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | suspended | revoked
    contact_email: Mapped[str] = mapped_column(String(160), default="")
    delivery_fee_plan: Mapped[dict] = mapped_column(JSON, default=dict)  # tarifs négociés (sinon grille)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at = created()
    updated_at = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PartnerWebhook(Base):
    __tablename__ = "partner_webhooks"
    id: Mapped[str] = pk("whk_")
    partner_id: Mapped[str] = fk("partners.id", nullable=False)
    url: Mapped[str] = mapped_column(String(300))
    events: Mapped[list] = mapped_column(JSON, default=list)  # [] = tous
    secret_encrypted: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at = created()


class WebhookDelivery(Base):
    """Envoi signé d'un événement à un partenaire, avec nouvelles tentatives (§17.7)."""
    __tablename__ = "webhook_deliveries"
    id: Mapped[str] = pk("wd_")
    webhook_id: Mapped[str] = fk("partner_webhooks.id", nullable=False)
    partner_id: Mapped[str] = fk("partners.id", nullable=False)
    event_id: Mapped[str] = mapped_column(String(40), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending|sent|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at = mapped_column(DateTime, default=utcnow, index=True)
    last_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()
    sent_at = mapped_column(DateTime, nullable=True)
    __table_args__ = (UniqueConstraint("webhook_id", "event_id"),)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("partner_id", "key"),)
    id: Mapped[str] = pk("idk_")
    partner_id: Mapped[str] = fk("partners.id", nullable=False)
    key: Mapped[str] = mapped_column(String(80))
    request_hash: Mapped[str] = mapped_column(String(64))
    delivery_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    expires_at = mapped_column(DateTime, nullable=False, index=True)
    created_at = created()


class ApiRequestLog(Base):
    """Journal des échanges partenaires (§2.1 historisation, §26 observabilité). Pas de corps sensible."""
    __tablename__ = "api_request_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(40), index=True)
    partner_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(160))
    status_code: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at = created()


# =========================================================================== livraisons (§13)
class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("partner_id", "external_reference"),)
    id: Mapped[str] = pk("dlv_")
    number: Mapped[str] = mapped_column(String(24), unique=True)
    partner_id: Mapped[str] = fk("partners.id", nullable=False)
    external_reference: Mapped[str] = mapped_column(String(80))
    correlation_id: Mapped[str] = mapped_column(String(64), default="")
    # CREATED | VALIDATED | PENDING_DISPATCH | OFFERING | ASSIGNED | PICKUP_PENDING | PICKED_UP | IN_TRANSIT |
    # RELAY_PENDING | RELAYED | DELIVERY_PENDING | DELIVERED | FAILED | CANCELLED | DISPUTED
    status: Mapped[str] = mapped_column(String(18), default="CREATED", index=True)
    delivery_type: Mapped[str] = mapped_column(String(20), default="intra_department")
    pickup: Mapped[dict] = mapped_column(JSON)  # {name,address,lat,lng,contact_name,contact_phone,instructions,window}
    dropoff: Mapped[dict] = mapped_column(JSON)
    parcel: Mapped[dict] = mapped_column(JSON, default=dict)  # {count,description,weight_kg,fragile,cod_amount}
    constraints: Mapped[dict] = mapped_column(JSON, default=dict)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)
    pickup_commune_id: Mapped[str | None] = fk("communes.id")
    pickup_sector_id: Mapped[str | None] = fk("sectors.id")
    dropoff_commune_id: Mapped[str | None] = fk("communes.id")
    dropoff_sector_id: Mapped[str | None] = fk("sectors.id")
    distance_km: Mapped[float] = mapped_column(Float, default=0)
    estimated_duration_min: Mapped[int] = mapped_column(Integer, default=0)
    actual_duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fee: Mapped[Decimal] = mapped_column(MONEY, default=ZERO)
    cod_amount: Mapped[Decimal] = mapped_column(MONEY, default=ZERO)
    pickup_code: Mapped[str] = mapped_column(String(8), default="")  # vérification de la remise au coursier
    delivery_code: Mapped[str] = mapped_column(String(8), default="")  # vérification à destination
    rating_token_hash: Mapped[str] = mapped_column(String(64), default="")
    queue_reason: Mapped[str] = mapped_column(String(255), default="")
    dispatch_attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_dispatch_at = mapped_column(DateTime, nullable=True, index=True)
    escalated_at = mapped_column(DateTime, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(String(255), default="")
    failure_reason: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()
    validated_at = mapped_column(DateTime, nullable=True)
    assigned_at = mapped_column(DateTime, nullable=True)
    picked_up_at = mapped_column(DateTime, nullable=True)
    completed_at = mapped_column(DateTime, nullable=True)
    partner = relationship("Partner")
    segments = relationship("DeliverySegment", back_populates="delivery", order_by="DeliverySegment.sequence",
                            lazy="selectin")


class DeliverySegment(Base):
    """Segment d'une livraison (§13.2) : une seule affectation active par segment."""
    __tablename__ = "delivery_segments"
    __table_args__ = (UniqueConstraint("delivery_id", "sequence"),)
    id: Mapped[str] = pk("seg_")
    delivery_id: Mapped[str] = fk("deliveries.id", nullable=False)
    sequence: Mapped[int] = mapped_column(Integer)
    origin: Mapped[dict] = mapped_column(JSON)
    destination: Mapped[dict] = mapped_column(JSON)
    origin_commune_id: Mapped[str | None] = fk("communes.id")
    origin_sector_id: Mapped[str | None] = fk("sectors.id")
    destination_commune_id: Mapped[str | None] = fk("communes.id")
    courier_id: Mapped[str | None] = fk("couriers.id")
    group_id: Mapped[str | None] = fk("courier_groups.id")
    # waiting | pending_dispatch | offering | assigned | picked_up | in_transit | handover_pending |
    # completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(18), default="waiting", index=True)
    distance_km: Mapped[float] = mapped_column(Float, default=0)
    estimated_duration_min: Mapped[int] = mapped_column(Integer, default=0)
    actual_duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    assigned_at = mapped_column(DateTime, nullable=True)
    started_at = mapped_column(DateTime, nullable=True)
    completed_at = mapped_column(DateTime, nullable=True)
    handover_confirmed_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delivery = relationship("Delivery", back_populates="segments")
    courier = relationship("Courier")


class DeliveryOffer(Base):
    """Offre individuelle (§12) : un seul destinataire, une seule offre en attente par coursier."""
    __tablename__ = "delivery_offers"
    id: Mapped[str] = pk("off_")
    delivery_id: Mapped[str] = fk("deliveries.id", nullable=False)
    segment_id: Mapped[str] = fk("delivery_segments.id", nullable=False)
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    # created | presented | accepted | rejected | expired | cancelled
    status: Mapped[str] = mapped_column(String(10), default="created", index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    created_at = created()
    present_deadline = mapped_column(DateTime, nullable=False)  # délai pour être affichée
    presented_at = mapped_column(DateTime, nullable=True)
    presentation_proof: Mapped[dict] = mapped_column(JSON, default=dict)  # canal, ip, agent, horodatage
    expires_at = mapped_column(DateTime, nullable=True)  # délai de réponse après présentation
    responded_at = mapped_column(DateTime, nullable=True)
    quota_source: Mapped[str] = mapped_column(String(12), default="")  # monthly | compensation | direct_offers
    quota_consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    quota_reference_id: Mapped[str] = mapped_column(String(32), default="")
    rejection_reason: Mapped[str] = mapped_column(String(255), default="")
    expiry_cause: Mapped[str] = mapped_column(String(40), default="")
    decision_id: Mapped[str | None] = fk("regulation_decisions.id")
    courier = relationship("Courier")
    delivery = relationship("Delivery")


# Invariants 1–3 garantis par la base (index uniques partiels, PostgreSQL et SQLite) :
Index("uq_offer_pending_per_courier", DeliveryOffer.courier_id, unique=True,
      postgresql_where=text("status IN ('created','presented')"),
      sqlite_where=text("status IN ('created','presented')"))
Index("uq_offer_pending_per_segment", DeliveryOffer.segment_id, unique=True,
      postgresql_where=text("status IN ('created','presented')"),
      sqlite_where=text("status IN ('created','presented')"))
Index("uq_offer_accepted_per_segment", DeliveryOffer.segment_id, unique=True,
      postgresql_where=text("status = 'accepted'"), sqlite_where=text("status = 'accepted'"))


class DeliveryEvent(Base):
    """Historique des changements d'état (§13.4)."""
    __tablename__ = "delivery_events"
    id: Mapped[str] = pk("dev_")
    delivery_id: Mapped[str] = fk("deliveries.id", nullable=False)
    segment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    old_status: Mapped[str] = mapped_column(String(18), default="")
    new_status: Mapped[str] = mapped_column(String(18))
    actor_type: Mapped[str] = mapped_column(String(12))  # partner | courier | staff | system
    actor_id: Mapped[str] = mapped_column(String(32), default="")
    reason: Mapped[str] = mapped_column(String(255), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(16), default="system")  # api | web | worker | webhook
    created_at = created()


class TrackingPoint(Base):
    __tablename__ = "tracking_points"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    delivery_id: Mapped[str] = fk("deliveries.id", nullable=False)
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    milestone: Mapped[str] = mapped_column(String(24), default="")  # arrived_pickup | arrived_destination
    created_at = created()


class Rating(Base):
    """Évaluation associée à une livraison vérifiée (§14.4) — une seule par livraison."""
    __tablename__ = "ratings"
    id: Mapped[str] = pk("rat_")
    delivery_id: Mapped[str] = mapped_column(String(32), ForeignKey("deliveries.id"), unique=True)
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    score: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(String(500), default="")
    channel: Mapped[str] = mapped_column(String(12))  # partner | link
    status: Mapped[str] = mapped_column(String(12), default="published")  # published | flagged | hidden
    moderation_note: Mapped[str] = mapped_column(String(255), default="")
    contested: Mapped[bool] = mapped_column(Boolean, default=False)
    contest_text: Mapped[str] = mapped_column(String(500), default="")
    created_at = created()


# =========================================================================== qualité et régulation (§10, §14, §24)
class Sanction(Base):
    __tablename__ = "courier_sanctions"
    id: Mapped[str] = pk("snc_")
    courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    # warning | restriction | offer_suspension | admin_suspension | exclusion
    sanction_type: Mapped[str] = mapped_column(String(18))
    severity: Mapped[str] = mapped_column(String(8), default="minor")  # minor | serious | grave
    reason: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text, default="")
    start_at = mapped_column(DateTime, default=utcnow)
    end_at = mapped_column(DateTime, nullable=True)
    # active | ended | contested | overturned
    status: Mapped[str] = mapped_column(String(12), default="active", index=True)
    authority_id: Mapped[str | None] = fk("users.id")
    contest_text: Mapped[str] = mapped_column(Text, default="")
    contest_decision: Mapped[str] = mapped_column(Text, default="")
    created_at = created()
    courier = relationship("Courier")


class Incident(Base):
    """Incidents (§25) : métier, technique, communication, opérationnel, sécurité."""
    __tablename__ = "incidents"
    id: Mapped[str] = pk("inc_")
    kind: Mapped[str] = mapped_column(String(16))  # business|technical|communication|operational|security
    code: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text)
    delivery_id: Mapped[str | None] = fk("deliveries.id")
    courier_id: Mapped[str | None] = fk("couriers.id")
    group_id: Mapped[str | None] = fk("courier_groups.id")
    reported_by_type: Mapped[str] = mapped_column(String(12), default="system")
    reported_by_id: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | resolved
    is_dispute: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution: Mapped[str] = mapped_column(Text, default="")
    resolved_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolved_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class Recommendation(Base):
    """Recommandation d'un nouveau coursier (§10)."""
    __tablename__ = "recommendations"
    id: Mapped[str] = pk("rec_")
    recommending_courier_id: Mapped[str] = fk("couriers.id", nullable=False)
    candidate_name: Mapped[str] = mapped_column(String(120))
    candidate_email: Mapped[str] = mapped_column(String(160), index=True)
    candidate_phone: Mapped[str] = mapped_column(String(30), default="")
    transport_type: Mapped[str] = mapped_column(String(12), default="moto")
    commune_id: Mapped[str] = fk("communes.id", nullable=False)
    # invited | registered | verified | approved | rejected | expired
    status: Mapped[str] = mapped_column(String(12), default="invited", index=True)
    exceptional: Mapped[bool] = mapped_column(Boolean, default=False)
    candidate_user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decision_id: Mapped[str | None] = fk("regulation_decisions.id")
    review_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at = created()


class RegulationDecision(Base):
    """Décision explicable et reproductible (§22.5, §24.4)."""
    __tablename__ = "regulation_decisions"
    id: Mapped[str] = pk("dec_")
    # dispatch | density_increase | upgrade | recruitment | ratio | group_health | compensation |
    # compensation_block | direct_offers | forecast | escalation
    decision_type: Mapped[str] = mapped_column(String(20), index=True)
    scope_type: Mapped[str] = mapped_column(String(12))  # delivery | courier | group | commune | network
    scope_id: Mapped[str] = mapped_column(String(32), index=True)
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    inputs: Mapped[dict] = mapped_column(JSON, default=dict)
    rules_applied: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text)
    # info | proposed | approved | applied | rejected
    status: Mapped[str] = mapped_column(String(10), default="info", index=True)
    engine_version: Mapped[str] = mapped_column(String(32))
    rules_version: Mapped[int] = mapped_column(Integer)
    decided_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decided_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class Forecast(Base):
    """Prévision identifiée comme telle, avec son niveau de confiance (§16.4)."""
    __tablename__ = "forecasts"
    __table_args__ = (UniqueConstraint("scope_type", "scope_id", "horizon_start", "horizon_days"),)
    id: Mapped[str] = pk("fc_")
    scope_type: Mapped[str] = mapped_column(String(8))  # commune | sector | group
    scope_id: Mapped[str] = mapped_column(String(32), index=True)
    horizon_start = mapped_column(Date)
    horizon_days: Mapped[int] = mapped_column(Integer)
    predicted_demand: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    capacity_needed: Mapped[float] = mapped_column(Float)
    capacity_available: Mapped[float] = mapped_column(Float)
    saturation_risk: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at = created()


class DailyStat(Base):
    """Agrégats journaliers par commune (base des prévisions et des tableaux de bord)."""
    __tablename__ = "daily_stats"
    __table_args__ = (UniqueConstraint("day", "commune_id", "sector_id"),)
    id: Mapped[str] = pk("ds_")
    day = mapped_column(Date, index=True)
    commune_id: Mapped[str] = mapped_column(String(32), index=True)
    sector_id: Mapped[str] = mapped_column(String(32), default="")
    requests: Mapped[int] = mapped_column(Integer, default=0)
    offers: Mapped[int] = mapped_column(Integer, default=0)
    delivered: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    unassigned: Mapped[int] = mapped_column(Integer, default=0)


# =========================================================================== transverses
class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = pk("doc_")
    key: Mapped[str] = mapped_column(String(255), unique=True)
    kind: Mapped[str] = mapped_column(String(24))
    owner_type: Mapped[str] = mapped_column(String(24))
    owner_id: Mapped[str] = mapped_column(String(32), index=True)
    filename: Mapped[str] = mapped_column(String(160), default="")
    uploaded_by_id: Mapped[str | None] = fk("users.id")
    created_at = created()


class Counter(Base):
    __tablename__ = "document_counters"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=0)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = pk("ntf_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    category: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(255), default="")
    dedup_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    read_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class AuditLog(Base):
    """Journal d'audit (§21.5) — jamais de secret ni de mot de passe."""
    __tablename__ = "audit_logs"
    id: Mapped[str] = pk("aud_")
    actor_type: Mapped[str] = mapped_column(String(12), default="user")
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    resource_type: Mapped[str] = mapped_column(String(30))
    resource_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    after: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(String(255), default="")
    correlation_id: Mapped[str] = mapped_column(String(40), default="")
    origin: Mapped[str] = mapped_column(String(80), default="")
    created_at = created()


class OutboxEvent(Base):
    """Transactional outbox : écrit dans la même transaction que l'opération métier (§18.7)."""
    __tablename__ = "outbox_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(36), unique=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    entity_id: Mapped[str] = mapped_column(String(32), default="")
    correlation_id: Mapped[str] = mapped_column(String(64), default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at = created()


class JobRun(Base):
    __tablename__ = "job_runs"
    id: Mapped[str] = pk("job_")
    job: Mapped[str] = mapped_column(String(60))
    key: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="running")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at = created()
    finished_at = mapped_column(DateTime, nullable=True)


Index("ix_offers_courier_created", DeliveryOffer.courier_id, DeliveryOffer.created_at)
Index("ix_deliveries_partner_created", Delivery.partner_id, Delivery.created_at)
Index("ix_quota_sub", QuotaMovement.subscription_id, QuotaMovement.movement_type)
