"""Phase 1 tracking pipeline: ingest -> detect -> track -> Re-ID -> match -> store.

Cameras are read in their own threads; the main loop merges their frames in timestamp
order and runs detection batched across cameras. Time-ordered processing matters for
offline evaluation: otherwise a fast-decoding camera could be matched before the
camera the person actually came from has been processed. The stage boundaries
(frames in, TrackResult out, MatchResult out) are where Redis Streams slot in later.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone

import cv2
import numpy as np

from smarteye.config import Config
from smarteye.db.models import Camera, Embedding, Person, Sighting
from smarteye.db.session import make_session_factory, sync_topology
from smarteye.tracking.detect_track import CameraTracker, PersonDetector
from smarteye.tracking.ingest import VideoSource
from smarteye.tracking.matcher import Matcher, Topology
from smarteye.tracking.recorder import ClipRecorder
from smarteye.tracking.reid import build_extractor
from smarteye.tracking.service import load_gallery
from smarteye.tracking.track_buffer import TrackBuffer
from smarteye.tracking.types import Frame, MatchResult, TrackResult

log = logging.getLogger(__name__)
_END = object()


def to_dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


def to_ts(dt: datetime) -> float:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


class _CameraWorker:
    def __init__(self, cam, cfg: Config, extractor, start_ts: float | None):
        ing, tr, rd, rc = cfg.ingest, cfg.tracker, cfg.reid, cfg.recorder
        fps = ing.get("sample_fps", 8)
        self.camera_id = cam.id
        self.source = VideoSource(cam.id, cam.source, fps, ing.get("reconnect_sec", 5),
                                  ing.get("realtime", False), start_ts)
        self.tracker = CameraTracker(**tr)
        # track_buffer is counted in processed frames, so the lost timeout in seconds is buffer/fps
        lost_sec = (tr.get("track_buffer", 30) + 2) / fps
        self.buffer = TrackBuffer(cam.id, extractor, rd.get("best_n", 5), rd.get("min_frames", 3),
                                  rd.get("min_box_height", 60), rd.get("max_track_sec", 60), lost_sec)
        self.recorder = ClipRecorder(cam.id, cfg.media_dir, fps,
                                     keep_sec=rc.get("clip_max_sec", 15) + rc.get("clip_pre_sec", 2) + lost_sec + 2,
                                     pre_sec=rc.get("clip_pre_sec", 2), post_sec=rc.get("clip_post_sec", 1),
                                     max_sec=rc.get("clip_max_sec", 15), codec=rc.get("codec", "mp4v"))
        self.q: queue.Queue = queue.Queue(maxsize=16)
        self.head: Frame | None = None
        self.done = False
        self.thread = threading.Thread(target=self._read, daemon=True, name=f"cam{cam.id}")

    def _read(self):
        try:
            for f in self.source.frames():
                self.q.put(f)
        except Exception:
            log.exception("camera %s reader failed", self.camera_id)
        self.q.put(_END)

    def peek(self, timeout: float | None) -> Frame | None:
        if self.head is None and not self.done:
            try:
                item = self.q.get(timeout=timeout)
            except queue.Empty:
                return None
            if item is _END:
                self.done = True
            else:
                self.head = item
        return self.head


class TrackingPipeline:
    def __init__(self, cfg: Config, on_sighting: Callable[[TrackResult, MatchResult, dict], None] | None = None,
                 show: bool = False):
        self.cfg = cfg
        self.on_sighting = on_sighting
        self.show = show
        self.live_dir = cfg.media_dir / "live"
        self.live_dir.mkdir(parents=True, exist_ok=True)
        self._live_ts: dict[int, float] = {}
        self.Session = make_session_factory(cfg.database_url)
        with self.Session() as db:
            sync_topology(db, cfg)
        m = cfg.matcher
        d = cfg.detector
        self.detector = PersonDetector(d.get("model", "yolov8n.pt"), d.get("conf", 0.35),
                                       d.get("imgsz", 640), str(d.get("device", "cpu")))
        self.extractor = build_extractor(cfg.reid, str(d.get("device", "cpu")))
        topo = Topology([(l.cam_a, l.cam_b, l.avg_travel_sec, l.max_travel_sec) for l in cfg.links],
                        m.get("same_camera_gap_sec", 10), m.get("topology_required", True),
                        m.get("default_max_travel_sec", 120))
        with self.Session() as db:  # warm start: Global IDs survive restarts
            gallery, next_id = load_gallery(db, self.extractor.name, m.get("gallery_size", 20),
                                            m.get("prototype_momentum", 0.8))
        self.matcher = Matcher(topo, gallery, m.get("match_threshold", 0.70), m.get("uncertain_threshold", 0.55),
                               m.get("travel_penalty", 0.10))
        self.matcher.set_next_id(next_id)
        log.info("Re-ID model %s, gallery warm start: %d persons", self.extractor.name, len(gallery.prototypes))
        self.local_to_global: dict[tuple[int, int], int] = {}
        self.stats = {"frames": 0, "sightings": 0, "new": 0, "auto": 0, "uncertain": 0}

    # ---------------------------------------------------------------- processing
    def run(self, start_ts: float | None = None, max_seconds: float | None = None) -> dict:
        start_ts = start_ts if start_ts is not None else time.time()
        workers = [_CameraWorker(c, self.cfg, self.extractor, start_ts + c.offset_sec) for c in self.cfg.cameras]
        live = any(not w.source.is_file for w in workers) or self.cfg.ingest.get("realtime", False)
        self._set_status([w.camera_id for w in workers], "online")
        for w in workers:
            w.thread.start()
        frame_dt = 1.0 / self.cfg.ingest.get("sample_fps", 8)
        t_start = time.time()
        try:
            while True:
                heads = [(w, w.peek(0.5 if live else None)) for w in workers if not w.done]
                heads = [(w, f) for w, f in heads if f is not None]
                if not heads:
                    if all(w.done for w in workers):
                        break
                    continue
                t_min = min(f.ts for _, f in heads)
                batch = [(w, f) for w, f in heads if f.ts <= t_min + frame_dt]
                for w, _ in batch:
                    w.head = None
                self._process(batch)
                if max_seconds and time.time() - t_start > max_seconds:
                    break
        except KeyboardInterrupt:
            log.info("stopping")
        finally:
            for w in workers:
                w.source.stop()
                for t in w.buffer.flush_all():
                    self._handle(w, t)
            self._set_status([w.camera_id for w in workers], "offline")
            if self.show:
                cv2.destroyAllWindows()
        return self.stats

    def _process(self, batch: list[tuple[_CameraWorker, Frame]]):
        boxes = self.detector([f.image for _, f in batch])
        for (w, f), b in zip(batch, boxes):
            tracks = w.tracker.update(b, f.image)
            w.recorder.push(f.ts, f.image, tracks)
            for t in w.buffer.update(f.ts, f.image, tracks):
                self._handle(w, t)
            self.stats["frames"] += 1
            self._publish_live(w.camera_id, f, tracks)
            if self.show:
                self._draw(w.camera_id, f, tracks)
        if self.show:
            cv2.waitKey(1)

    def _handle(self, w: _CameraWorker, t: TrackResult):
        # The local-track -> Global ID mapping is kept after a track ends: ByteTrack can revive a
        # briefly lost track under the same ID, which must continue the same person.
        res = self.matcher.match(t)
        self.local_to_global[(t.camera_id, t.local_track_id)] = res.global_id
        clip, snap = w.recorder.save(t, res.global_id)
        row = self._store(t, res, clip, snap)
        self.stats["sightings"] += 1
        self.stats[res.status] += 1
        log.info("cam %s track %s -> G%s (%s, %.2f)", t.camera_id, t.local_track_id, res.global_id,
                 res.status, res.score)
        if self.on_sighting:
            self.on_sighting(t, res, row)

    def _store(self, t: TrackResult, res: MatchResult, clip: str | None, snap: str | None) -> dict:
        with self.Session() as db:
            p = db.get(Person, res.global_id)
            if p is None:
                p = Person(global_id=res.global_id, first_seen=to_dt(t.start_ts))
                db.add(p)
            p.last_seen = to_dt(t.end_ts)
            s = Sighting(global_id=res.global_id, camera_id=t.camera_id, local_track_id=t.local_track_id,
                         start_ts=to_dt(t.start_ts), end_ts=to_dt(t.end_ts), bbox=t.bbox,
                         confidence=round(res.score, 4), match_status=res.status,
                         candidates=res.candidates or None, clip_path=clip, snapshot_path=snap)
            db.add(s)
            db.flush()
            db.add(Embedding(sighting_id=s.sighting_id, vector=t.embedding.astype(np.float32).tobytes(),
                             model=self.extractor.name))
            db.commit()
            return {"sighting_id": s.sighting_id, "global_id": res.global_id, "camera_id": t.camera_id,
                    "start_ts": t.start_ts, "end_ts": t.end_ts, "status": res.status, "score": res.score,
                    "clip_path": clip, "snapshot_path": snap}

    def _set_status(self, cam_ids: list[int], status: str):
        with self.Session() as db:
            for cid in cam_ids:
                if cam := db.get(Camera, cid):
                    cam.status = status
            db.commit()

    def _publish_live(self, cam_id: int, f: Frame, tracks: np.ndarray):
        """Latest annotated frame per camera for the dashboard live view (about 3 per second)."""
        now = time.time()
        if now - self._live_ts.get(cam_id, 0) < 0.33:
            return
        self._live_ts[cam_id] = now
        img = self._annotate(cam_id, f, tracks)
        img = cv2.resize(img, (960, int(960 * img.shape[0] / img.shape[1])))
        path = self.live_dir / f"cam{cam_id}.jpg"
        tmp = path.with_suffix(".tmp")
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            tmp.write_bytes(jpg.tobytes())
            try:
                tmp.replace(path)  # atomic, so the API never reads half a file
            except PermissionError:  # Windows: reader has it open; skip this frame
                pass

    def _draw(self, cam_id: int, f: Frame, tracks: np.ndarray):
        img = self._annotate(cam_id, f, tracks)
        cv2.imshow(f"camera {cam_id}", cv2.resize(img, (640, int(640 * img.shape[0] / img.shape[1]))))

    def _annotate(self, cam_id: int, f: Frame, tracks: np.ndarray) -> np.ndarray:
        img = f.image.copy()
        for x1, y1, x2, y2, tid in tracks:
            gid = self.local_to_global.get((cam_id, int(tid)))
            label = f"G{gid}" if gid else f"L{int(tid)}"
            cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)), (0, 200, 0), 2)
            cv2.putText(img, label, (int(x1), int(y1) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 0), 2)
        return img
