from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from smarteye.api.app import create_app
from smarteye.api.auth import hash_password
from smarteye.config import load_config
from smarteye.db.models import AuditLog, Camera, Embedding, Person, Sighting, User

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FakeExtractor:
    name = "m"


@pytest.fixture
def client(tmp_path):
    cfg = replace(load_config(), database_url=f"sqlite:///{(tmp_path / 't.db').as_posix()}",
                  media_dir=tmp_path / "media", api={"jwt_secret": "test-secret-0123456789-abcdefghijklmnop"})
    (tmp_path / "media").mkdir()
    snap = tmp_path / "media" / "s1.jpg"
    snap.write_bytes(b"jpg")
    app = create_app(cfg)
    app.state.models = (None, FakeExtractor())
    with app.state.Session() as s:
        for name, role in [("admin", "admin"), ("op", "operator"), ("mgr", "manager")]:
            s.add(User(username=name, password_hash=hash_password("password1"), role=role))
        s.add_all([Camera(camera_id=1, name="A", rtsp_url="a"), Camera(camera_id=2, name="B", rtsp_url="b")])
        for gid, cam, minute, status in [(1, 1, 0, "new"), (1, 2, 1, "uncertain"), (2, 1, 5, "new")]:
            if not s.get(Person, gid):
                s.add(Person(global_id=gid, first_seen=T0, last_seen=T0))
            s.flush()
            st = Sighting(global_id=gid, camera_id=cam, local_track_id=gid, match_status=status, confidence=0.5,
                          start_ts=T0 + timedelta(minutes=minute), end_ts=T0 + timedelta(minutes=minute, seconds=20),
                          snapshot_path=str(snap))
            s.add(st)
            s.flush()
            v = np.zeros(512, np.float32); v[gid] = 1
            s.add(Embedding(sighting_id=st.sighting_id, vector=v.tobytes(), model="m"))
        s.commit()
    return TestClient(app)


def login(c, user):
    r = c.post("/api/auth/login", data={"username": user, "password": "password1"})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_auth_and_roles(client):
    assert client.get("/api/cameras").status_code == 401
    assert client.post("/api/auth/login", data={"username": "op", "password": "bad"}).status_code == 401
    op, mgr, adm = login(client, "op"), login(client, "mgr"), login(client, "admin")
    assert client.get("/api/auth/me", headers=op).json()["role"] == "operator"
    assert client.post("/api/cameras", json={"name": "C", "rtsp_url": "c"}, headers=op).status_code == 403
    assert client.get("/api/audit-logs", headers=op).status_code == 403
    assert client.post("/api/matches/2/confirm", headers=mgr).status_code == 403
    logs = client.get("/api/audit-logs", headers=mgr).json()
    assert {"login", "login_failed"} <= {l["action"] for l in logs}
    assert client.post("/api/users", json={"username": "new", "password": "password2", "role": "operator"},
                       headers=adm).status_code == 201


def test_cameras_and_links(client):
    adm = login(client, "admin")
    c = client.post("/api/cameras", json={"name": "C", "rtsp_url": "c", "map_x": 1, "map_y": 2}, headers=adm).json()
    assert client.put(f"/api/cameras/{c['camera_id']}", json={"name": "C2", "rtsp_url": "c"},
                      headers=adm).json()["name"] == "C2"
    l = client.post("/api/camera-links", json={"cam_a": 2, "cam_b": 1, "avg_travel_sec": 10, "max_travel_sec": 30},
                    headers=adm).json()
    assert (l["cam_a"], l["cam_b"]) == (1, 2)
    assert client.delete("/api/cameras/1", headers=adm).status_code == 409  # has sightings
    assert client.delete(f"/api/cameras/{c['camera_id']}", headers=adm).status_code == 204
    assert len(client.get("/api/cameras", headers=adm).json()) == 2


def test_persons_review_search_report(client):
    op = login(client, "op")
    assert {p["global_id"] for p in client.get("/api/persons", headers=op).json()} == {1, 2}
    tl = client.get("/api/persons/1/sightings", headers=op).json()
    assert len(tl) == 2 and tl[0]["snapshot"] == "/api/media/s1.jpg"
    assert client.get(tl[0]["snapshot"], headers=op).content == b"jpg"
    assert client.get("/api/media/../t.db", headers=op).status_code == 404

    assert [m["sighting_id"] for m in client.get("/api/matches/uncertain", headers=op).json()] == [2]
    r = client.post("/api/matches/2/reject", headers=op).json()
    assert r["global_id"] == 3 and r["status"] == "rejected"

    hits = client.post("/api/search", data={"sighting_id": 3, "top_k": 2}, headers=op).json()
    assert hits[0]["global_id"] == 2

    assert client.post("/api/persons/3/merge?into=1", headers=op).json()["sightings_moved"] == 1
    rep = client.get("/api/reports/1", headers=op)
    assert rep.status_code == 200 and rep.text.count("\n") == 3  # header + 2 rows
    with client.app.state.Session() as s:
        assert {"confirm_match", "search", "merge", "export"} <= {a.action for a in s.query(AuditLog)}
