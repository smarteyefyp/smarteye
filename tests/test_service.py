from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from smarteye.db.models import AuditLog, Camera, Embedding, Person, Sighting
from smarteye.db.session import make_session_factory
from smarteye.tracking import service as svc

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def db():
    with make_session_factory("sqlite://")() as s:
        s.add_all([Camera(camera_id=1, name="A", rtsp_url="a"), Camera(camera_id=2, name="B", rtsp_url="b")])
        for gid, cam, minute, status in [(1, 1, 0, "new"), (1, 2, 1, "uncertain"), (2, 1, 5, "new")]:
            if not s.get(Person, gid):
                s.add(Person(global_id=gid, first_seen=T0))
            s.flush()
            st = Sighting(global_id=gid, camera_id=cam, local_track_id=gid, match_status=status,
                          start_ts=T0 + timedelta(minutes=minute), end_ts=T0 + timedelta(minutes=minute, seconds=20))
            s.add(st)
            s.flush()
            v = np.zeros(512, np.float32); v[gid] = 1
            s.add(Embedding(sighting_id=st.sighting_id, vector=v.tobytes(), model="m"))
        s.commit()
        yield s


def test_gallery_and_search(db):
    g, next_id = svc.load_gallery(db, "m")
    assert set(g.prototypes) == {1, 2} and next_id == 3
    q = np.zeros(512, np.float32); q[2] = 1
    assert svc.search(db, g, q, 2)[0]["global_id"] == 2
    assert svc.load_gallery(db, "other-model")[0].prototypes == {}


def test_reject_splits_into_new_person(db):
    s = svc.resolve_match(db, 2, "reject")
    assert s.global_id == 3 and s.match_status == "rejected"
    assert [r["sighting_id"] for r in svc.timeline(db, 1)] == [1]


def test_merge_and_audit(db):
    assert svc.merge_persons(db, 2, 1) == 1
    assert db.get(Person, 2).status == "merged" and len(svc.timeline(db, 1)) == 3
    assert db.query(AuditLog).filter_by(action="merge").count() == 1


def test_retention_removes_old(db):
    assert svc.apply_retention(db, days=30) == 3
    assert db.query(Sighting).count() == 0 and db.query(Person).count() == 0
