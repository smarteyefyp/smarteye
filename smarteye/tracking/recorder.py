"""Snapshot + short clip per sighting (FR-16, FR-21). Local disk now; MinIO later."""
from __future__ import annotations

import logging
from collections import deque
from pathlib import Path

import cv2
import numpy as np

from smarteye.tracking.types import TrackResult

log = logging.getLogger(__name__)
CLIP_WIDTH = 640
class ClipRecorder:
    def __init__(self, camera_id: int, media_dir: Path, fps: float, keep_sec: float,
                 pre_sec: float = 2, post_sec: float = 1, max_sec: float = 15, codec: str = "mp4v"):
        self.camera_id = camera_id
        self.dir = media_dir / f"cam{camera_id}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.fps = fps
        self.codec = codec  # avc1 (H.264, browser-playable) needs an OpenCV build with an H.264 encoder
        self.pre, self.post, self.max = pre_sec, post_sec, max_sec
        self.buf: deque = deque(maxlen=int(fps * keep_sec))  # (ts, small_frame, scale, tracks)

    def push(self, ts: float, image: np.ndarray, tracks: np.ndarray) -> None:
        scale = CLIP_WIDTH / image.shape[1]
        small = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1 else image.copy()
        self.buf.append((ts, small, min(scale, 1.0), tracks.copy()))

    def save(self, t: TrackResult, global_id: int) -> tuple[str | None, str | None]:
        stem = f"g{global_id}_t{t.local_track_id}_s{t.segment}_{int(t.start_ts)}"
        snap_path = None
        if t.snapshot is not None:
            snap_path = self.dir / f"{stem}.jpg"
            cv2.imwrite(str(snap_path), t.snapshot)

        t0 = max(t.start_ts - self.pre, t.end_ts - self.max)
        frames = [f for f in self.buf if t0 <= f[0] <= t.end_ts + self.post]
        if not frames:
            return None, str(snap_path) if snap_path else None
        h, w = frames[0][1].shape[:2]
        clip_path = self.dir / f"{stem}.mp4"
        writer = cv2.VideoWriter(str(clip_path), cv2.VideoWriter_fourcc(*self.codec), self.fps, (w, h))
        for _, img, scale, tracks in frames:
            img = img.copy()
            for x1, y1, x2, y2, tid in tracks:
                if int(tid) == t.local_track_id:
                    p1, p2 = (int(x1 * scale), int(y1 * scale)), (int(x2 * scale), int(y2 * scale))
                    cv2.rectangle(img, p1, p2, (0, 0, 255), 2)
                    cv2.putText(img, f"G{global_id}", (p1[0], max(p1[1] - 5, 12)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
            writer.write(img)
        writer.release()
        return str(clip_path), str(snap_path) if snap_path else None
