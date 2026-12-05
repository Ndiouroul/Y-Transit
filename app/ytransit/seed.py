"""Référentiel et données de démonstration (développement uniquement, jamais en production).

Crée le territoire de Dakar et Thiès (régions, départements, communes, secteurs), des coursiers vérifiés
avec un mot de passe de démonstration, des groupes et une application partenaire de démonstration.
"""
import os

from sqlalchemy import select
from werkzeug.security import generate_password_hash

from .db import Session
from .models import Commune, Department, Partner, Region, Sector, User
from .services import couriers, groups, partners, quotas, rules
from .utils import utcnow

TERRITORY = {
    "Dakar": {
        "Dakar": [("Dakar-Plateau", "DKR-PLT", 14.6708, -17.4376, 3, 34000),
                  ("Médina", "DKR-MED", 14.6840, -17.4520, 2.5, 90000),
                  ("Grand Yoff", "DKR-GYF", 14.7360, -17.4570, 3, 150000),
                  ("Parcelles Assainies", "DKR-PAS", 14.7670, -17.4410, 3, 160000)],
        "Pikine": [("Pikine Ouest", "PKN-OUE", 14.7550, -17.3950, 3, 120000),
                   ("Thiaroye", "PKN-THR", 14.7470, -17.3600, 3, 80000)],
        "Guédiawaye": [("Golf Sud", "GDW-GLF", 14.7760, -17.3960, 3, 90000)],
        "Rufisque": [("Rufisque Est", "RFQ-EST", 14.7160, -17.2730, 4, 60000)],
    },
    "Thiès": {"Thiès": [("Thiès Nord", "THS-NRD", 14.8010, -16.9260, 4, 120000)]},
}
SECTORS = [("Centre", "commercial", 0.0, 0.0, 1.0, 1.5), ("Résidentiel", "residential", 0.008, 0.006, 1.0, 1.0),
           ("Périphérie", "peripheral", -0.01, 0.01, 1.2, 0.6)]


def seed_demo():
    if Session.scalar(select(Region.id).limit(1)):
        return "Référentiel déjà présent."
    rules.ensure_default()
    for rname, deps in TERRITORY.items():
        region = Region(name=rname)
        Session.add(region)
        Session.flush()
        for dname, communes in deps.items():
            dep = Department(region_id=region.id, name=dname)
            Session.add(dep)
            Session.flush()
            for name, code, lat, lng, radius, pop in communes:
                c = Commune(department_id=dep.id, name=name, code=code, center_lat=lat, center_lng=lng,
                            radius_km=radius, population_estimate=pop, density_limit=8, recruitment_open=True,
                            relay_lat=lat + 0.002, relay_lng=lng + 0.002, relay_address=f"Point relais {name}")
                Session.add(c)
                Session.flush()
                for sname, kind, dlat, dlng, acc, act in SECTORS:
                    Session.add(Sector(commune_id=c.id, name=sname, kind=kind, center_lat=lat + dlat,
                                       center_lng=lng + dlng, radius_km=1.5, accessibility_index=acc,
                                       activity_index=act))
                Session.flush()
    pwd = os.getenv("DEMO_PASSWORD") or "demo-coursier-2026"
    made = 0
    for code in ("DKR-PLT", "DKR-GYF", "PKN-OUE"):
        commune = Session.scalar(select(Commune).where(Commune.code == code))
        for i in range(1, 4):
            email = f"coursier{i}.{code.lower()}@demo.ytransit.local"
            user = User(email=email, pseudo=f"cr{i}-{code.lower()}", first_name=f"Coursier{i}", last_name=commune.name,
                        phone=f"+22177000{made:04d}", state="active", password_hash=generate_password_hash(pwd),
                        email_verified_at=utcnow())
            Session.add(user)
            Session.flush()
            c = couriers.create_pending_profile(user, commune)
            c.transport_type = ("moto", "bicycle", "car")[i % 3]
            c.max_load_kg = {"moto": 30, "bicycle": 10, "car": 150}[c.transport_type]
            c.documents = {"id_card": "demo", "photo": "demo", "license": "demo", "vehicle": "demo"}
            c.verification_status = "verified"
            c.last_lat, c.last_lng, c.last_position_at = commune.center_lat, commune.center_lng, utcnow()
            couriers.set_status(c, "AVAILABLE", "Démonstration")
            quotas.ensure_classic(c)
            groups.place_new_courier(c)
            made += 1
    if not Session.scalar(select(Partner.id).limit(1)):
        p, _key = partners.create(None, "Y-Food (démo)", "", list(partners.PERMISSIONS), actor_type="platform")
        Session.flush()
        # La clé n'est jamais journalisée : la régénérer depuis /gestion/partenaires (affichage unique).
        print(f"Partenaire de démonstration : {p.client_id} (clé à régénérer depuis la console)")
    return f"Référentiel créé ; {made} coursiers de démonstration (mot de passe : variable DEMO_PASSWORD)."
