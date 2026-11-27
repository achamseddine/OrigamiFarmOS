"""Animal photos (master prompt Package 10; architecture/ADR-009-ANIMAL-PHOTOS.md).

    a photo of Bella from the tablet's camera (or the gallery), sent as JSON
    → checked as an image, turned the right way up, every bit of metadata
      (the GPS of the barn) dropped, re-encoded at 1,600 px and a 320 px thumbnail
    → her primary photo, shown wherever she is, at a stable address on the
      farm server that serves it only to a signed-in person of her farm
    → a second photo, made primary; the first removed with a reason, kept on file
"""
from __future__ import annotations

import base64
import io
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.domain import photo_models as ph
from tests.conftest import auth_headers

API = "/api/v1"
BELLA = "cow-744"
WORKER = "karim.worker@origami.farm"
ACCOUNTANT = "nadine.acct@origami.farm"


@pytest.fixture(autouse=True)
def media(tmp_path, monkeypatch):
    monkeypatch.setenv("FARMOS_MEDIA_DIR", str(tmp_path / "media"))
    return tmp_path / "media"


def _h(client, email="rami@origami.farm", **extra):
    return {**auth_headers(client, email), **extra}


def _jpeg(width=3000, height=2000, *, colour=(120, 90, 60), orientation=None, gps=False) -> bytes:
    img = Image.new("RGB", (width, height), colour)
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation  # Orientation
    if gps:
        exif[0x8825] = {1: "N", 2: (33.0, 51.0, 0.0), 3: "E", 4: (35.0, 52.0, 0.0)}  # GPSInfo: the barn
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, exif=exif.tobytes())
    return buf.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _upload(client, data: bytes, *, animal=BELLA, email="rami@origami.farm", headers=None, **extra):
    return client.post(f"{API}/animals/{animal}/photos", headers=headers or _h(client, email),
                       json={"data_base64": _b64(data), "content_type": "image/jpeg", **extra})


def _file(client, link: str, email="rami@origami.farm"):
    """Fetch a photo as the app's image does: with the sign-in."""
    return client.get(link, headers=_h(client, email))


class TestTheAcceptanceScenario:
    def test_a_photo_checked_turned_stripped_shown_and_replaced(self, client, db_session, media):
        session, _ = db_session
        raw = _jpeg(orientation=6, gps=True)  # taken with the tablet on its side, in the barn
        r = _upload(client, raw, caption="Bella in the north pasture", taken_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
        assert r.status_code == 201, r.text
        p = r.json()
        assert p["is_primary"] is True and p["duplicate"] is False
        # Turned the right way up (orientation 6 is a quarter turn) and at most 1,600 px.
        assert (p["width"], p["height"]) == (1067, 1600)
        assert max(p["thumb_width"], p["thumb_height"]) == 320

        full = _file(client, p["url"])
        assert full.status_code == 200 and full.headers["content-type"] == "image/jpeg"
        stored = Image.open(io.BytesIO(full.content))
        assert stored.size == (1067, 1600)
        # Nothing of the camera's metadata is kept: no GPS, no orientation tag.
        assert dict(stored.getexif()) == {}
        thumb = _file(client, p["thumb_url"])
        assert thumb.status_code == 200 and max(Image.open(io.BytesIO(thumb.content)).size) == 320

        # Her record shows it, at its thumbnail's stable address.
        bella = client.get(f"{API}/animals/{BELLA}", headers=_h(client)).json()
        assert bella["photo_path"] == f"{API}/animal-photos/{p['id']}/file?size=thumb"
        assert _file(client, bella["photo_path"]).status_code == 200

        # A second photo; made primary; the first removed with a reason and kept on file.
        second = _upload(client, _jpeg(800, 600, colour=(10, 200, 10))).json()
        assert second["is_primary"] is False
        assert client.post(f"{API}/animal-photos/{second['id']}/primary", headers=_h(client), json={}).json()["is_primary"] is True
        assert client.get(f"{API}/animals/{BELLA}", headers=_h(client)).json()["photo_path"].startswith(f"{API}/animal-photos/{second['id']}/")
        assert client.post(f"{API}/animal-photos/{p['id']}/remove", headers=_h(client), json={}).status_code == 422
        r = client.post(f"{API}/animal-photos/{p['id']}/remove", headers=_h(client), json={"reason": "blurred"})
        assert r.status_code == 200 and r.json()["status"] == "removed" and r.json()["remove_reason"] == "blurred"
        assert _file(client, p["url"]).status_code == 404
        listed = client.get(f"{API}/animals/{BELLA}/photos", headers=_h(client)).json()
        assert [x["id"] for x in listed] == [second["id"]]
        assert session.scalar(select(func.count(ph.AnimalPhoto.id))) == 2  # the removed one stays on file

    def test_removing_the_last_photo_clears_her_picture_and_the_next_becomes_primary(self, client):
        a = _upload(client, _jpeg(400, 300)).json()
        b = _upload(client, _jpeg(400, 300, colour=(1, 2, 3))).json()
        client.post(f"{API}/animal-photos/{a['id']}/remove", headers=_h(client), json={"reason": "wrong cow"})
        assert client.get(f"{API}/animals/{BELLA}/photos", headers=_h(client)).json()[0]["is_primary"] is True
        client.post(f"{API}/animal-photos/{b['id']}/remove", headers=_h(client), json={"reason": "wrong cow"})
        assert client.get(f"{API}/animals/{BELLA}", headers=_h(client)).json()["photo_path"] is None


class TestOnceAndOnlyImages:
    def test_the_same_photo_twice_or_a_retry_is_one_photo(self, client, db_session):
        session, _ = db_session
        raw = _jpeg(500, 500)
        first = _upload(client, raw).json()
        again = _upload(client, raw)
        assert again.status_code == 201 and again.json()["id"] == first["id"] and again.json()["duplicate"] is True
        key = {"Idempotency-Key": "photo-retry-1"}
        other = _jpeg(500, 500, colour=(200, 0, 0))
        one = _upload(client, other, headers=_h(client, **key)).json()
        two = _upload(client, other, headers=_h(client, **key)).json()
        assert one["id"] == two["id"]
        assert session.scalar(select(func.count(ph.AnimalPhoto.id))) == 2

    def test_a_png_is_taken_and_stored_as_a_jpeg(self, client):
        img = Image.new("RGBA", (640, 480), (0, 0, 255, 128))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        r = _upload(client, buf.getvalue(), content_type="image/png")
        assert r.status_code == 201, r.text
        assert Image.open(io.BytesIO(_file(client, r.json()["url"]).content)).format == "JPEG"

    def test_what_is_not_a_photo_is_refused(self, client):
        assert _upload(client, b"%PDF-1.4 not a photo at all").status_code == 422
        r = client.post(f"{API}/animals/{BELLA}/photos", headers=_h(client), json={"data_base64": "not base64 !!", "content_type": "image/jpeg"})
        assert r.status_code == 422
        assert _upload(client, b"").status_code == 422

    def test_a_decompression_bomb_and_a_huge_file_are_refused(self, client):
        bomb = io.BytesIO()
        Image.new("L", (9000, 5000)).save(bomb, "PNG")  # 45 megapixels of nothing, a few KB on the wire
        assert _upload(client, bomb.getvalue(), content_type="image/png").status_code == 422
        big = b"\xff\xd8" + b"0" * (8 * 1024 * 1024 + 10)
        assert _upload(client, big).status_code == 413

    def test_a_photo_cannot_be_dated_in_the_future_and_keeps_its_offline_time(self, client):
        taken = (datetime.now(timezone.utc) - timedelta(hours=5)).replace(microsecond=0)
        r = _upload(client, _jpeg(300, 300), taken_at=taken.isoformat())
        assert datetime.fromisoformat(r.json()["taken_at"]) == taken
        later = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        assert _upload(client, _jpeg(300, 300, colour=(9, 9, 9)), taken_at=later).status_code == 422


class TestTheLinks:
    def test_a_photo_is_served_only_to_a_signed_in_person_of_its_farm(self, client, db_session):
        session, _ = db_session
        from app.core.security import hash_password
        from app.domain import models

        p = _upload(client, _jpeg(600, 400)).json()
        assert p["thumb_url"] == f"{API}/animal-photos/{p['id']}/file?size=thumb"
        # Never a public media URL: no sign-in, no photo.
        assert client.get(p["thumb_url"]).status_code == 401
        assert _file(client, p["thumb_url"]).status_code == 200
        # Karim looks after the animals: he sees it; Nadine (accounts) does not.
        assert _file(client, p["url"], WORKER).status_code == 200
        assert _file(client, p["url"], ACCOUNTANT).status_code == 403
        session.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
        session.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                                role="manager", language="en"))
        session.commit()
        assert _file(client, p["url"], "m@other.farm").status_code == 404
        assert client.get(f"{API}/animal-photos/{p['id']}/file?size=huge", headers=_h(client)).status_code == 422

    def test_a_missing_file_is_a_clear_404_not_a_crash(self, client, media):
        p = _upload(client, _jpeg(300, 200)).json()
        for f in media.rglob("*.jpg"):
            f.unlink()
        r = _file(client, p["url"])
        assert r.status_code == 404 and "missing" in r.json()["detail"]

    def test_no_one_can_point_an_animal_at_a_photo_by_hand(self, client):
        p = _upload(client, _jpeg(300, 300)).json()
        r = client.put(f"{API}/animals/cow-214", headers=_h(client), json={"photo_path": f"animal-photo:{p['id']}"})
        assert r.status_code == 422, r.text


class TestWhoAndWhichFarm:
    def test_roles_and_farms(self, client, db_session):
        session, _ = db_session
        from app.core.security import hash_password
        from app.domain import models

        # Karim looks after the animals: he takes photos. Nadine (accounts) does not.
        assert _upload(client, _jpeg(300, 300), email=WORKER).status_code == 201
        assert _upload(client, _jpeg(300, 300, colour=(5, 5, 5)), email=ACCOUNTANT).status_code == 403
        session.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
        session.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                                role="manager", language="en"))
        session.commit()
        other = _h(client, "m@other.farm")
        assert client.get(f"{API}/animals/{BELLA}/photos", headers=other).status_code == 404
        assert _upload(client, _jpeg(300, 300, colour=(7, 7, 7)), email="m@other.farm").status_code == 404
        photo = client.get(f"{API}/animals/{BELLA}/photos", headers=_h(client)).json()[0]
        assert client.post(f"{API}/animal-photos/{photo['id']}/remove", headers=other, json={"reason": "x"}).status_code == 404
