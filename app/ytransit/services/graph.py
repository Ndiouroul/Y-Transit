"""Relations Y-Transit projetées dans ArangoDB (pile de données Cons : PostgreSQL + ArangoDB + SeaweedFS).

PostgreSQL reste la source de vérité ; ArangoDB reçoit une **projection des relations** entre entités, réconciliée
par le worker (socle.graph). Elle peut être reconstruite à tout moment (`rebuild`). Seuls des identifiants et des
attributs non sensibles sont copiés : jamais d'e-mail, de téléphone, de nom de personne, de secret ni de montant
de paiement.
"""
from ..db import Session
from ..models import (
    Commune, Courier, CourierGroup, CourierSector, Delivery, DeliverySegment,
    Department, GroupSector, PackageSubscription, Partner, Rating, Region,
    Sector, User)
from ..socle import graph as g
from ..socle.graph import Edge as E, Vertex as V

GRAPH = "ytransit"

VERTICES = [
    V("users", User, ('state',)),
    V("regions", Region, ('name', 'country_code')),
    V("departments", Department, ('name',)),
    V("communes", Commune, ('name', 'code')),
    V("sectors", Sector, ('name', 'kind')),
    V("couriers", Courier, ('number', 'verification_status', 'transport_type', 'status', 'trust_level')),
    V("groups", CourierGroup, ('name', 'status')),
    V("partners", Partner, ('name', 'status')),
    V("deliveries", Delivery, ('number', 'status', 'delivery_type', 'created_at')),
    V("subscriptions", PackageSubscription, ('package_code', 'status', 'period_start', 'period_end')),
]

EDGES = [
    E("in_region", Department, "departments", "id", "regions", "region_id", ()),
    E("in_department", Commune, "communes", "id", "departments", "department_id", ()),
    E("in_commune", Sector, "sectors", "id", "communes", "commune_id", ()),
    E("is_user", Courier, "couriers", "id", "users", "user_id", ()),
    E("based_in", Courier, "couriers", "id", "communes", "commune_id", ()),
    E("member_of", Courier, "couriers", "id", "groups", "group_id", ()),
    E("covers", CourierSector, "couriers", "courier_id", "sectors", "sector_id", ()),
    E("group_in", CourierGroup, "groups", "id", "communes", "commune_id", ()),
    E("group_covers", GroupSector, "groups", "group_id", "sectors", "sector_id", ('coverage_status',)),
    E("requested_by", Delivery, "deliveries", "id", "partners", "partner_id", ()),
    E("picks_up_in", Delivery, "deliveries", "id", "communes", "pickup_commune_id", ()),
    E("drops_off_in", Delivery, "deliveries", "id", "communes", "dropoff_commune_id", ()),
    E("carried", DeliverySegment, "couriers", "courier_id", "deliveries", "delivery_id", ('sequence', 'status')),
    E("subscribed", PackageSubscription, "couriers", "courier_id", "subscriptions", "id", ()),
    E("rated", Rating, "deliveries", "delivery_id", "couriers", "courier_id", ('score', 'status')),
]


def sync():
    return g.scheduled(Session, GRAPH, VERTICES, EDGES)


def rebuild():
    return g.rebuild(Session, GRAPH, VERTICES, EDGES)


def stats():
    return g.stats(VERTICES, EDGES)


def neighbors(collection, key, depth=1):
    return g.neighbors(GRAPH, f"{collection}/{g.key(key)}", depth)


def export(dest_dir):
    return g.export(dest_dir, VERTICES, EDGES)
