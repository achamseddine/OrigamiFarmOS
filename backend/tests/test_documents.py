"""Documents attached to the farm's records (vision gap W7).

    the vet's report (a PDF) on Bella; a photographed delivery note
    → listed on the record, served only to a signed-in person who may see it,
      a photo re-encoded without its camera metadata
    → the same file twice is one document; a PDF with scripts, a half PDF, a
      text file or 11 MB are refused
    → removed with a reason by an approver, never deleted: listed as removed,
      no longer served; another farm sees nothing
"""
from __future__ import annotations

import base64
import io

import pytest
from sqlalchemy import select

from app.domain import document_models as dm
from app.domain import models
from tests.conftest import auth_headers

API = "/api/v1"
BELLA = "cow-744"
WORKER = "karim.worker@origami.farm"
PDF = b"%PDF-1.4\n1 0 obj<< /Type /Catalog >>endobj\ntrailer<< /Root 1 0 R >>\n%%EOF\n"


@pytest.fixture(autouse=True)
def media_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FARMOS_MEDIA_DIR", str(tmp_path / "media"))


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _png_with_exif() -> bytes:
    from PIL import Image

    img = Image.new("RGB", (120, 80), (200, 30, 30))
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # camera make: must not survive
    img.save(buf, "PNG", exif=exif)
    return buf.getvalue()


def _add(client, email="rami@origami.farm", **over):
    body = {"entity_type": "animal", "entity_id": BELLA, "doc_type": "vet_report", "title": "Dr Haddad, lameness visit", "data_base64": _b64(PDF), **over}
    return client.post(f"{API}/documents", headers=auth_headers(client, email), json=body)


def test_a_vet_report_on_bella_listed_served_and_kept_once(client, db_session):
    r = _add(client)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["content_type"] == "application/pdf" and d["size_bytes"] == len(PDF) and d["file_url"] == f"/documents/{d['id']}/file"
    assert _add(client).json()["id"] == d["id"]  # the same file again: one document
    rows = client.get(f"{API}/documents", headers=auth_headers(client), params={"entity_type": "animal", "entity_id": BELLA}).json()
    assert [x["id"] for x in rows] == [d["id"]]
    f = client.get(f"{API}{d['file_url']}", headers=auth_headers(client))
    assert f.status_code == 200 and f.content == PDF and f.headers["content-type"] == "application/pdf"
    assert client.get(f"{API}{d['file_url']}").status_code == 401


def test_a_photographed_page_loses_its_camera_metadata(client):
    r = _add(client, doc_type="delivery_note", title="Delivery note DN-311", data_base64=_b64(_png_with_exif()))
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["content_type"] == "image/jpeg"
    raw = client.get(f"{API}{d['file_url']}", headers=auth_headers(client)).content
    assert raw[:3] == b"\xff\xd8\xff" and b"PhoneMaker" not in raw


@pytest.mark.parametrize("raw,status", [
    (b"%PDF-1.4\n1 0 obj<< /OpenAction << /JS (app.alert(1)) >> >>endobj\n%%EOF", 422),
    (b"%PDF-1.4\n1 0 obj<<>>endobj\n", 422),
    (b"just some text", 422),
    (b"%PDF-1.4\n" + b"0" * (10 * 1024 * 1024) + b"\n%%EOF", 413),
])
def test_what_is_refused(client, raw, status):
    assert _add(client, data_base64=_b64(raw)).status_code == status


def test_the_rules_of_record_type_title_and_rights(client, db_session):
    assert _add(client, entity_type="weather").status_code == 422
    assert _add(client, entity_id="no-such-cow").status_code == 404
    assert _add(client, doc_type="love_letter").status_code == 422
    assert _add(client, title="  ").status_code == 422
    assert _add(client, data_base64="not base64!").status_code == 422


def test_removed_with_a_reason_never_deleted(client, db_session):
    db, _ = db_session
    d = _add(client).json()
    url = f"{API}/documents/{d['id']}/remove"
    assert client.post(url, headers=auth_headers(client), json={"reason": " "}).status_code == 422
    assert client.post(url, headers=auth_headers(client, WORKER), json={"reason": "mine"}).status_code == 403
    r = client.post(url, headers=auth_headers(client), json={"reason": "Wrong cow"})
    assert r.status_code == 200 and r.json()["status"] == "removed" and r.json()["file_url"] is None
    assert client.get(f"{API}/documents/{d['id']}/file", headers=auth_headers(client)).status_code == 410
    assert client.get(f"{API}/documents", headers=auth_headers(client), params={"entity_type": "animal", "entity_id": BELLA}).json() == []
    kept = client.get(f"{API}/documents", headers=auth_headers(client),
                      params={"entity_type": "animal", "entity_id": BELLA, "include_removed": True}).json()
    assert kept[0]["removed_reason"] == "Wrong cow"
    assert db.scalar(select(models.AuditLog).where(models.AuditLog.action == "document_removed"))
    assert db.get(dm.Document, d["id"]) is not None


def test_another_farm_sees_nothing(client, db_session):
    db, _ = db_session
    from app.core.security import hash_password

    d = _add(client).json()
    db.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
    db.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                       role="manager", language="en"))
    db.commit()
    other = auth_headers(client, "m@other.farm")
    assert client.get(f"{API}/documents/{d['id']}/file", headers=other).status_code == 404
    assert client.get(f"{API}/documents", headers=other, params={"entity_type": "animal", "entity_id": BELLA}).status_code == 404
    assert _add(client, "m@other.farm").status_code == 404
