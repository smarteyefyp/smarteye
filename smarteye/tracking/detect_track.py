"""Person detection (YOLO, FR-09) + per-camera ByteTrack (FR-11).

One detector is shared by all cameras (batched inference); each camera keeps its own
tracker state so Local Track IDs are independent per camera.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import numpy as np

PERSON = 0  # COCO class id


class PersonDetector:
    def __init__(self, model: str = "yolov8n.pt", conf: float = 0.35, imgsz: int = 640, device: str = "cpu"):
        from ultralytics import YOLO
        self.model = YOLO(model)
        self.kw = dict(conf=conf, imgsz=imgsz, device=device, classes=[PERSON], verbose=False)
        self._lock = threading.Lock()  # model is shared between camera threads

    def __call__(self, images: list[np.ndarray]):
        """Returns ultralytics Boxes (numpy) per image."""
        with self._lock:
            results = self.model.predict(images, **self.kw)
        return [r.boxes.cpu().numpy() for r in results]


class CameraTracker:
    def __init__(self, **params):
        from ultralytics.trackers.byte_tracker import BYTETracker
        args = SimpleNamespace(track_high_thresh=0.5, track_low_thresh=0.1, new_track_thresh=0.6,
                               track_buffer=30, match_thresh=0.8, fuse_score=True)
        for k, v in params.items():
            setattr(args, k, v)
        try:  # ultralytics < 8.4 scales track_buffer by frame_rate/30; 30 keeps it in raw frames
            self.tracker = BYTETracker(args, frame_rate=30)
        except TypeError:
            self.tracker = BYTETracker(args)

    def update(self, boxes, image: np.ndarray) -> np.ndarray:
        """Returns Nx5 [x1, y1, x2, y2, track_id] for confirmed tracks in this frame."""
        out = self.tracker.update(boxes, image)
        return np.asarray(out[:, :5], dtype=np.float32) if len(out) else np.zeros((0, 5), np.float32)
