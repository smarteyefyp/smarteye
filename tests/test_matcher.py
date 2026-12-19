import numpy as np
import pytest

from smarteye.tracking.matcher import Gallery, Matcher, Topology
from smarteye.tracking.types import TrackResult

rng = np.random.default_rng(0)


def vec(seed_vec=None, noise=0.0):
    v = rng.normal(size=512) if seed_vec is None else seed_vec + rng.normal(size=512) * noise
    return (v / np.linalg.norm(v)).astype(np.float32)


def track(cam, tid, start, end, emb):
    return TrackResult(cam, tid, start, end, emb, [0, 0, 10, 30])


@pytest.fixture
def matcher():
    # cams 1-2 linked (avg 15s, max 60s); cam 3 is not linked to anything
    topo = Topology([(1, 2, 15, 60)], same_camera_gap=10)
    return Matcher(topo, Gallery(), match_threshold=0.70, uncertain_threshold=0.55)


def test_same_person_across_linked_cameras(matcher):
    a = vec()
    r1 = matcher.match(track(1, 1, 0, 10, a))
    r2 = matcher.match(track(2, 7, 25, 40, vec(a, 0.02)))
    assert r1.status == "new" and r2.status == "auto" and r2.global_id == r1.global_id


def test_different_person_gets_new_id(matcher):
    r1 = matcher.match(track(1, 1, 0, 10, vec()))
    r2 = matcher.match(track(2, 2, 25, 40, vec()))
    assert r2.status == "new" and r2.global_id != r1.global_id


def test_unlinked_camera_is_not_candidate(matcher):
    a = vec()
    r1 = matcher.match(track(1, 1, 0, 10, a))
    r2 = matcher.match(track(3, 1, 20, 30, a))
    assert r2.global_id != r1.global_id


def test_travel_time_window(matcher):
    a = vec()
    r1 = matcher.match(track(1, 1, 0, 10, a))
    r2 = matcher.match(track(2, 1, 10 + 61, 80, a))  # longer than max_travel 60s
    assert r2.global_id != r1.global_id


def test_simultaneous_tracks_cannot_share_id(matcher):
    a = vec()
    r1 = matcher.match(track(1, 1, 0, 10, a))
    r2 = matcher.match(track(1, 2, 5, 12, a))  # overlaps in time -> must be someone else
    assert r2.global_id != r1.global_id


def test_same_camera_reentry(matcher):
    a = vec()
    r1 = matcher.match(track(1, 1, 0, 10, a))
    r2 = matcher.match(track(1, 5, 14, 20, vec(a, 0.02)))
    assert r2.global_id == r1.global_id


def test_uncertain_band(matcher):
    a = vec()
    b = vec()
    mixed = (0.62 * a + np.sqrt(1 - 0.62 ** 2) * (b - (b @ a) * a) / np.linalg.norm(b - (b @ a) * a))
    r1 = matcher.match(track(1, 1, 0, 10, a))
    r2 = matcher.match(track(2, 1, 25, 30, mixed.astype(np.float32)))  # cos ~0.62 minus small penalty
    assert r2.status == "uncertain" and r2.global_id == r1.global_id
    assert r2.candidates[0]["global_id"] == r1.global_id


def test_long_track_segments_keep_id(matcher):
    a = vec()
    r1 = matcher.match(track(1, 9, 0, 60, a))
    seg = track(1, 9, 60, 120, vec(a, 0.5))
    seg.segment = 1
    assert matcher.match(seg).global_id == r1.global_id


def test_search_by_image(matcher):
    a, b = vec(), vec()
    ga = matcher.match(track(1, 1, 0, 10, a)).global_id
    matcher.match(track(1, 2, 0, 10, b))
    assert matcher.gallery.search(vec(a, 0.02), top_k=1)[0][0] == ga


def test_revived_track_keeps_id(matcher):
    a = vec()
    r1 = matcher.match(track(3, 5, 0, 10, a))
    assert matcher.match(track(3, 5, 13, 20, vec(a, 0.5))).global_id == r1.global_id
