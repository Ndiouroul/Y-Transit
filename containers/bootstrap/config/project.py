"""Schéma de bootstrap propre à y-transit (reconstruction).

⚠️  Hypothèse : noms de collections, arêtes et topics déduits du domaine.
À confirmer avec les sources réelles.
"""
from __future__ import annotations

from .schema import ArangoSchema, EdgeDefinition, GraphDefinition

# Laisser None tant qu'un alembic.ini réel n'est pas présent.
ALEMBIC_INI: str | None = None

ARANGO_SCHEMA = ArangoSchema(
    collections=('lignes', 'arrets', 'trajets', 'vehicules', 'reservations',),
    edge_collections=('dessert', 'correspond', 'affecte',),
    graphs=(
        GraphDefinition(
            name='reseau',
            edges=(
                EdgeDefinition('dessert', ('lignes',), ('arrets',)),
                EdgeDefinition('correspond', ('arrets',), ('arrets',)),
                EdgeDefinition('affecte', ('vehicules',), ('trajets',))
            ),
        ),
    ),
)

BUCKETS = ('y-transit-assets', 'y-transit-maps',)
TOPICS = ('trip.created', 'booking.confirmed',)
