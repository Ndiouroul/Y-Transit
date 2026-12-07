"""Analyse IA des pièces des coursiers via Y-GPU (socle.ai_review) : soumission, suivi, repli, liens signés."""
from sqlalchemy import select

from ytransit.db import Session
from ytransit.models import Courier
from ytransit.socle import medialink, ygpu_client


def _pending_courier():
    rows = Session.scalars(select(Courier)).all()
    for other in rows[1:]:
        other.verification_status = "verified"
    c = rows[0]
    c.verification_status = "pending"
    c.documents = {"id_card": "couriers/x/id.png", "photo": "couriers/x/p.png", "license": "couriers/x/l.png",
                   "vehicle": "couriers/x/v.png"}
    c.ai_review = {}
    Session.commit()
    return c


def test_ai_review_flow(app, world, monkeypatch):
    from ytransit.services import ai_review
    c = _pending_courier()
    app.config.update(YGPU_ENABLED=True, YGPU_BASE_URL="http://ygpu.test/api/v1", YGPU_API_KEY="k" * 40,
                      YGPU_MEDIA_BASE_URL="http://y-transit:8000")
    sent = {}

    def validate(payload):
        sent.update(payload)
        return {"analysis_status": "PENDING", "request_id": payload["request_id"]}

    monkeypatch.setattr(ygpu_client, "validate", validate)
    monkeypatch.setattr(ygpu_client, "validation_status", lambda rid: {
        "analysis_status": "COMPLETED", "status": "review_required", "document_type": "dossier_coursier",
        "fields": [{"name": "nom", "value": "Diop"}], "findings": [{"message": "Permis expiré"}]})
    assert ai_review.run() == 1
    Session.commit()
    Session.refresh(c)
    assert c.ai_review["state"] == "pending" and sent["context"]["task"] == "document"
    urls = [i["url"] for i in sent["entity"]["images"]]
    assert len(urls) == 4 and all(u.startswith("http://y-transit:8000/media/t/") for u in urls)
    key, query = urls[0].split("/media/t/")[1].split("?")
    exp, sig = query.replace("exp=", "").split("&sig=")
    assert medialink.check(app.config["SECRET_KEY"], key, exp, sig)
    ai_review.run()
    Session.commit()
    Session.refresh(c)
    assert c.ai_review["state"] == "done" and c.ai_review["result"]["fields"][0]["value"] == "Diop"
    assert c.verification_status == "pending"  # proposition seulement : la décision reste humaine


def test_ai_review_unavailable_and_disabled(app, world, monkeypatch):
    from ytransit.services import ai_review
    c = _pending_courier()
    app.config.update(YGPU_ENABLED=False)
    ai_review.run()
    Session.commit()
    Session.refresh(c)
    assert c.ai_review["state"] == "disabled"
    c.ai_review = {}
    Session.commit()
    app.config.update(YGPU_ENABLED=True, YGPU_BASE_URL="http://ygpu.test/api/v1", YGPU_API_KEY="k" * 40)

    def down(payload):
        raise ygpu_client.YGPUUnavailable("HTTP 503")
    monkeypatch.setattr(ygpu_client, "validate", down)
    ai_review.run()
    Session.commit()
    Session.refresh(c)
    assert c.ai_review["state"] == "unavailable" and c.ai_review["attempts"] == 1


def test_signed_media_route(app, client):
    from ytransit.services import storage
    storage.put_bytes("couriers/t/doc.png", b"\x89PNG-test", "image/png")
    url = medialink.url("", "/media/t", app.config["SECRET_KEY"], "couriers/t/doc.png", 60)
    assert client.get(url).data == b"\x89PNG-test"
    assert client.get(url.replace("sig=", "sig=0")).status_code == 404
    assert client.get("/media/t/couriers/t/doc.png").status_code == 404
