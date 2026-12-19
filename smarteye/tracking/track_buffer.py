"""Per-camera accumulation of local tracks -> TrackResult with best-N-frame embedding."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from smarteye.tracking.reid import l2n
from smarteye.tracking.types import TrackResult


def crop_quality(img: np.ndarray, box, frame_shape) -> float:
    """Higher for large, sharp, fully-visible crops (proxy for 'unoccluded best frames')."""
    x1, y1, x2, y2 = box
    h, w = frame_shape[:2]
    area = (x2 - x1) * (y2 - y1) / (w * h)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sharp = min(cv2.Laplacian(gray, cv2.CV_64F).var() / 500.0, 1.0)
    edge_cut = 0.5 if (x1 <= 2 or y1 <= 2 or x2 >= w - 2 or y2 >= h - 2) else 1.0
    aspect = (y2 - y1) / max(x2 - x1, 1)
    aspect_ok = 1.0 if 1.5 <= aspect <= 4.5 else 0.6  # standing person ~ 2-3
    return float(np.sqrt(area) * (0.5 + 0.5 * sharp) * edge_cut * aspect_ok)


@dataclass
class _Track:
    track_id: int
    start_ts: float
    last_ts: float
    frames: int = 0
    segment: int = 0
    best: list = field(default_factory=list)  # [(quality, crop, box)] sorted desc


class TrackBuffer:
    def __init__(self, camera_id: int, extractor, best_n: int = 5, min_frames: int = 3,
                 min_box_height: int = 60, max_track_sec: float = 60, lost_after_sec: float = 4.0):
        self.camera_id = camera_id
        self.extractor = extractor
        self.best_n = best_n
        self.min_frames = min_frames
        self.min_box_height = min_box_height
        self.max_track_sec = max_track_sec
        self.lost_after_sec = lost_after_sec
        self.tracks: dict[int, _Track] = {}

    def update(self, ts: float, image: np.ndarray, tracks: np.ndarray) -> list[TrackResult]:
        """tracks: Nx5 array [x1,y1,x2,y2,track_id]. Returns finished/flushed tracks."""
        h, w = image.shape[:2]
        for x1, y1, x2, y2, tid in tracks:
            tid = int(tid)
            t = self.tracks.get(tid) or self.tracks.setdefault(tid, _Track(tid, ts, ts))
            t.last_ts, t.frames = ts, t.frames + 1
            box = [max(0, x1), max(0, y1), min(w, x2), min(h, y2)]
            if box[3] - box[1] < self.min_box_height:
                continue
            crop = image[int(box[1]):int(box[3]), int(box[0]):int(box[2])]
            if crop.size == 0:
                continue
            q = crop_quality(crop, box, image.shape)
            if len(t.best) < self.best_n or q > t.best[-1][0]:
                t.best.append((q, crop.copy(), box))
                t.best.sort(key=lambda b: b[0], reverse=True)
                del t.best[self.best_n:]

        out = []
        for tid, t in list(self.tracks.items()):
            if ts - t.last_ts > self.lost_after_sec:
                out += self._finish(self.tracks.pop(tid))
            elif ts - t.start_ts >= self.max_track_sec:   # flush long-lived tracks periodically
                out += self._finish(t, final=False)
                t.start_ts, t.frames, t.best, t.segment = ts, 0, [], t.segment + 1
        return out

    def flush_all(self) -> list[TrackResult]:
        out = []
        for tid in list(self.tracks):
            out += self._finish(self.tracks.pop(tid))
        return out

    def _finish(self, t: _Track, final: bool = True) -> list[TrackResult]:
        if t.frames < self.min_frames or not t.best:
            return []
        embs = self.extractor([c for _, c, _ in t.best])
        weights = np.array([q for q, _, _ in t.best], dtype=np.float32)
        emb = l2n((embs * weights[:, None]).sum(0))
        _, snap, box = t.best[0]
        return [TrackResult(self.camera_id, t.track_id, t.start_ts, t.last_ts, emb,
                            [float(v) for v in box], snap, t.frames, t.segment, final)]
