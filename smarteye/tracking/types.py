from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Frame:
    camera_id: int
    ts: float              # epoch seconds (wall clock for RTSP, video start + offset for files)
    index: int
    image: np.ndarray      # BGR


@dataclass
class TrackResult:
    """A finished (or flushed) local track, ready for cross-camera matching."""
    camera_id: int
    local_track_id: int
    start_ts: float
    end_ts: float
    embedding: np.ndarray            # L2-normalised
    bbox: list[float]                # representative box x1,y1,x2,y2
    snapshot: np.ndarray | None = None
    num_frames: int = 0
    segment: int = 0                 # >0 when a long track was flushed in several parts
    final: bool = True               # False for an intermediate flush of a still-running track


@dataclass
class MatchResult:
    global_id: int
    score: float
    status: str                       # new / auto / uncertain
    candidates: list[dict] = field(default_factory=list)  # [{global_id, score}] best first
