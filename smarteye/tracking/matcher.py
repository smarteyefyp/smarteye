"""Cross-camera matching engine (System Design 5.1).

Pure Python/numpy so it can be unit-tested without models or a database.
The gallery is in-memory (fine for ~60k vectors, see DB design section 9);
swap `Gallery` for a Qdrant-backed class with the same methods when scaling out.

A new track's candidates must satisfy all of:
  * appearance  - cosine similarity to a past sighting or to the person's prototype,
  * topology    - the past sighting is in a linked camera (or the same camera, short re-entry gap),
  * travel time - the gap between that sighting's end and the new start is within max travel time,
  * exclusivity - the person is not seen elsewhere at an overlapping time (one body, one place).
"""
from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from smarteye.tracking.types import MatchResult, TrackResult


@dataclass
class GalleryEntry:
    global_id: int
    camera_id: int
    start_ts: float
    end_ts: float
    embedding: np.ndarray


class Topology:
    """Undirected camera graph with travel-time windows."""

    def __init__(self, links: list[tuple[int, int, float, float]], same_camera_gap: float,
                 topology_required: bool = True, default_max_travel: float = 120.0):
        self.edges: dict[tuple[int, int], tuple[float, float]] = {}
        for a, b, avg, mx in links:
            self.edges[(a, b)] = self.edges[(b, a)] = (float(avg), float(mx))
        self.same_camera_gap = same_camera_gap
        self.required = topology_required
        self.default_max = default_max_travel

    def window(self, from_cam: int, to_cam: int) -> tuple[float, float] | None:
        """(avg, max) travel seconds between cameras, or None if not reachable."""
        if from_cam == to_cam:
            return (0.0, self.same_camera_gap)
        if (from_cam, to_cam) in self.edges:
            return self.edges[(from_cam, to_cam)]
        return None if self.required else (self.default_max / 2, self.default_max)

    @property
    def max_window(self) -> float:
        vals = [mx for _, mx in self.edges.values()] + [self.same_camera_gap]
        if not self.required:
            vals.append(self.default_max)
        return max(vals)


class Gallery:
    def __init__(self, per_person: int = 20, momentum: float = 0.8):
        self.per_person = per_person
        self.momentum = momentum
        self.entries: dict[int, list[GalleryEntry]] = defaultdict(list)  # global_id -> recent sightings
        self.prototypes: dict[int, np.ndarray] = {}

    def add(self, e: GalleryEntry, update_prototype: bool = True) -> None:
        lst = self.entries[e.global_id]
        lst.append(e)
        if len(lst) > self.per_person:
            del lst[0]
        p = self.prototypes.get(e.global_id)
        if p is not None and not update_prototype:
            return
        p = e.embedding if p is None else self.momentum * p + (1 - self.momentum) * e.embedding
        self.prototypes[e.global_id] = p / (np.linalg.norm(p) + 1e-12)

    def merge(self, src: int, dst: int) -> None:
        self.entries[dst].extend(self.entries.pop(src, []))
        self.entries[dst].sort(key=lambda e: e.end_ts)
        del self.entries[dst][:-self.per_person]
        self.prototypes.pop(src, None)

    def search(self, emb: np.ndarray, top_k: int = 10) -> list[tuple[int, float]]:
        """Pure appearance search over all persons (used by search-by-image, FR-17)."""
        if not self.prototypes:
            return []
        ids = list(self.prototypes)
        scores = []
        for gid in ids:
            s = max([float(emb @ self.prototypes[gid])] + [float(emb @ e.embedding) for e in self.entries[gid]])
            scores.append(s)
        order = np.argsort(scores)[::-1][:top_k]
        return [(ids[i], scores[i]) for i in order]


class Matcher:
    def __init__(self, topology: Topology, gallery: Gallery, match_threshold: float = 0.70,
                 uncertain_threshold: float = 0.55, travel_penalty: float = 0.10):
        self.topology = topology
        self.gallery = gallery
        self.match_threshold = match_threshold
        self.uncertain_threshold = uncertain_threshold
        self.travel_penalty = travel_penalty
        self._next_id = 1
        self._lock = threading.Lock()
        # track key -> global id, so flushed segments of one long track keep their ID
        self._track_ids: dict[tuple[int, int], int] = {}

    def set_next_id(self, next_id: int) -> None:
        self._next_id = max(self._next_id, next_id)

    def _score_person(self, gid: int, t: TrackResult) -> float | None:
        """Appearance = mean of the top-3 similarities to the person's stored sightings (robust to
        one lucky outlier; the running-mean prototype is not used here because a prototype that has
        absorbed a wrong match drifts toward 'everyone' and snowballs further wrong merges).
        Gated by topology/travel time on the most recent reachable sighting."""
        entries = self.gallery.entries[gid]
        gate = None
        for e in entries:
            # exclusivity: overlapping in time with the new track -> cannot be the same person
            if e.start_ts < t.end_ts and t.start_ts < e.end_ts:
                return None
            gap = t.start_ts - e.end_ts
            win = self.topology.window(e.camera_id, t.camera_id)
            if win is not None and 0 <= gap <= win[1] and (gate is None or gap < gate[0]):
                gate = (gap, *win)
        if gate is None:
            return None
        sims = sorted((float(t.embedding @ e.embedding) for e in entries), reverse=True)[:3]
        gap, avg, mx = gate
        penalty = self.travel_penalty * min(1.0, abs(gap - avg) / mx) if mx > 0 else 0.0
        return sum(sims) / len(sims) - penalty

    def match(self, t: TrackResult) -> MatchResult:
        with self._lock:
            key = (t.camera_id, t.local_track_id)
            if key in self._track_ids:  # continuation of an already-matched long track
                gid = self._track_ids[key]
                self._add(gid, t)
                return MatchResult(gid, 1.0, "auto")

            scored = []
            for gid in list(self.gallery.prototypes):
                s = self._score_person(gid, t)
                if s is not None:
                    scored.append({"global_id": gid, "score": round(s, 4)})
            scored.sort(key=lambda d: d["score"], reverse=True)

            best = scored[0] if scored else None
            if best and best["score"] >= self.match_threshold:
                res = MatchResult(best["global_id"], best["score"], "auto", scored[:5])
            elif best and best["score"] >= self.uncertain_threshold:
                # provisional link, flagged for operator review (FR-22)
                res = MatchResult(best["global_id"], best["score"], "uncertain", scored[:5])
            else:
                res = MatchResult(self._next_id, best["score"] if best else 0.0, "new", scored[:5])
                self._next_id += 1
            self._track_ids[key] = res.global_id
            if len(self._track_ids) > 50_000:  # ByteTrack IDs never repeat within a run; drop the oldest
                for k in list(self._track_ids)[:10_000]:
                    del self._track_ids[k]
            # uncertain links do not shift the prototype until an operator confirms them
            self._add(res.global_id, t, update_prototype=res.status != "uncertain")
            return res

    def _add(self, gid: int, t: TrackResult, update_prototype: bool = True) -> None:
        self.gallery.add(GalleryEntry(gid, t.camera_id, t.start_ts, t.end_ts, t.embedding), update_prototype)

    def forget_track(self, camera_id: int, local_track_id: int) -> None:
        self._track_ids.pop((camera_id, local_track_id), None)
