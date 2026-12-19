"""Frame ingestion (FR-08, FR-10): RTSP streams or video files, sampled to a target FPS."""
from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from pathlib import Path

import cv2

from smarteye.tracking.types import Frame

log = logging.getLogger(__name__)


class VideoSource:
    def __init__(self, camera_id: int, source: str, sample_fps: float = 8,
                 reconnect_sec: float = 5, realtime: bool = False, start_ts: float | None = None):
        self.camera_id = camera_id
        self.source = source
        self.sample_fps = sample_fps
        self.reconnect_sec = reconnect_sec
        self.is_file = Path(source).exists()
        self.realtime = realtime
        # Files use a virtual clock (start_ts + video position) so offline runs give
        # realistic, reproducible timestamps; live streams use wall-clock time.
        self.start_ts = start_ts if start_ts is not None else time.time()
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True

    def frames(self) -> Iterator[Frame]:
        index = 0
        while not self.stopped:
            cap = cv2.VideoCapture(self.source)
            if not cap.isOpened():
                if self.is_file:
                    raise FileNotFoundError(f"cannot open video {self.source}")
                log.warning("camera %s unreachable, retrying in %ss", self.camera_id, self.reconnect_sec)
                time.sleep(self.reconnect_sec)
                continue
            src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            step = max(1, round(src_fps / self.sample_fps))
            pos, t0 = 0, time.time()
            while not self.stopped:
                if pos % step:
                    ok = cap.grab()  # skip decoding of unsampled frames
                    pos += 1
                    if not ok:
                        break
                    continue
                ok, img = cap.read()
                if not ok:
                    break
                if self.is_file:
                    offset = pos / src_fps
                    ts = self.start_ts + offset
                    if self.realtime and (lag := offset - (time.time() - t0)) > 0:
                        time.sleep(lag)
                else:
                    ts = time.time()
                yield Frame(self.camera_id, ts, index, img)
                index += 1
                pos += 1
            cap.release()
            if self.is_file:
                return  # end of file
            log.warning("camera %s stream dropped, reconnecting", self.camera_id)
            time.sleep(self.reconnect_sec)
