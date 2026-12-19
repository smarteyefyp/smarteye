"""REST API (System Design doc, section 6). Run: uvicorn smarteye.api.app:app --reload

The tracking pipeline runs as its own process (scripts/run_tracking.py) and writes to the
same database; this API reads it and applies operator corrections.
"""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from smarteye.api.auth import (ADMIN, ANY, AUDIT, ROLES, STAFF, current_user, get_db, hash_password,
                               jwt_secret, make_token, verify_password)
from smarteye.config import ROOT, Config, load_config
from smarteye.db.models import AuditLog, Camera, Location, CameraLink, Person, Sighting, User
from smarteye.db.session import make_session_factory
from smarteye.tracking import service as svc


# ------------------------------------------------------------------ schemas
class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8)
    role: str = Field("operator", pattern="^(" + "|".join(ROLES) + ")$")


class CameraIn(BaseModel):
    name: str = Field(min_length=1, examples=["Camera 4"])
    rtsp_url: str = Field(min_length=1, examples=["rtsp://user:pass@192.168.1.10:554/stream1"])
    map_x: float | None = None
    map_y: float | None = None
    location_id: int | None = Field(None, examples=[None])
    status: str = "offline"


class LinkIn(BaseModel):
    cam_a: int
    cam_b: int
    avg_travel_sec: int = Field(ge=0)
    max_travel_sec: int = Field(ge=0)


class UserPatch(BaseModel):
    role: str | None = Field(None, pattern="^(" + "|".join(ROLES) + ")$")
    is_active: bool | None = None
    password: str | None = Field(None, min_length=8)


class PersonPatch(BaseModel):
    label: str | None = None


# ------------------------------------------------------------------ helpers
def _cam(c: Camera) -> dict:
    return {"camera_id": c.camera_id, "name": c.name, "rtsp_url": c.rtsp_url, "map_x": c.map_x,
            "map_y": c.map_y, "location_id": c.location_id, "status": c.status}


def _link(l: CameraLink) -> dict:
    return {"link_id": l.link_id, "cam_a": l.cam_a, "cam_b": l.cam_b,
            "avg_travel_sec": l.avg_travel_sec, "max_travel_sec": l.max_travel_sec}


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or load_config()
    app = FastAPI(title="SmartEye API", version="1.0")
    app.state.cfg = cfg
    app.state.Session = make_session_factory(cfg.database_url)
    app.state.jwt_secret = jwt_secret(cfg.api)
    app.state.models = None
    models_lock = threading.Lock()
    media_root = cfg.media_dir.resolve()
    app.add_middleware(CORSMiddleware, allow_origins=cfg.api.get("cors_origins", []),
                       allow_methods=["*"], allow_headers=["*"])

    def media_url(path: str | None) -> str | None:
        if not path:
            return None
        try:
            return "/api/media/" + Path(path).resolve().relative_to(media_root).as_posix()
        except ValueError:
            return None

    rec = cfg.recorder

    def clip_offset(start: datetime, end: datetime) -> float:
        """Seconds into the clip where the sighting starts (clips have a pre-roll)."""
        a, b = svc.to_ts(start), svc.to_ts(end)
        return round(a - max(a - rec.get("clip_pre_sec", 2), b - rec.get("clip_max_sec", 15)), 2)

    def sighting_out(row: dict) -> dict:
        row = dict(row)
        row["clip"], row["snapshot"] = media_url(row["clip"]), media_url(row["snapshot"])
        row["clip_offset"] = clip_offset(row["start"], row["end"])
        return row

    transcode_lock = threading.Lock()

    def browser_mp4(src: Path) -> Path:
        """OpenCV writes MPEG-4 Part 2, which browsers cannot play: cache an H.264 copy."""
        dst = media_root / "_h264" / src.relative_to(media_root)
        if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
            return dst
        import subprocess
        import imageio_ffmpeg
        with transcode_lock:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(".tmp.mp4")
            r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(src),
                                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                                "-movflags", "+faststart", "-an", str(tmp)], capture_output=True)
            if r.returncode:
                raise HTTPException(500, "transcode failed: " + r.stderr.decode(errors="ignore")[-200:])
            tmp.replace(dst)
        return dst

    def reid_models():
        """Detector + Re-ID extractor, loaded on first search (takes a few seconds)."""
        with models_lock:
            if app.state.models is None:
                from smarteye.tracking.detect_track import PersonDetector
                from smarteye.tracking.reid import build_extractor
                d = cfg.detector
                dev = str(d.get("device", "cpu"))
                app.state.models = (PersonDetector(d.get("model", "yolov8n.pt"), d.get("conf", 0.35),
                                                   d.get("imgsz", 640), dev), build_extractor(cfg.reid, dev))
            return app.state.models

    def check_camera(db: Session, body: CameraIn, camera_id: int | None = None):
        if body.location_id is not None and db.get(Location, body.location_id) is None:
            raise HTTPException(422, f"location {body.location_id} does not exist (send null)")
        other = db.scalar(select(Camera).where(Camera.name == body.name))
        if other is not None and other.camera_id != camera_id:
            raise HTTPException(409, f"camera name '{body.name}' already used")

    def get_or_404(db: Session, model, key, what: str):
        obj = db.get(model, key)
        if obj is None:
            raise HTTPException(404, f"{what} {key} not found")
        return obj

    # -------------------------------------------------------------- auth / users
    @app.post("/api/auth/login")
    def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
        user = db.scalar(select(User).where(User.username == form.username))
        if user is None or not user.is_active or not verify_password(form.password, user.password_hash):
            svc.audit(db, "login_failed", None, username=form.username)
            db.commit()
            raise HTTPException(401, "wrong username or password")
        svc.audit(db, "login", user.user_id)
        db.commit()
        return {"access_token": make_token(user, app.state.jwt_secret, cfg.api.get("token_minutes", 480)),
                "token_type": "bearer", "role": user.role, "username": user.username}

    @app.get("/api/auth/me")
    def me(user: User = Depends(current_user)):
        return {"user_id": user.user_id, "username": user.username, "role": user.role}

    @app.get("/api/users")
    def list_users(db: Session = Depends(get_db), _=Depends(ADMIN)):
        return [{"user_id": u.user_id, "username": u.username, "role": u.role, "is_active": u.is_active}
                for u in db.scalars(select(User).order_by(User.user_id))]

    @app.post("/api/users", status_code=201)
    def create_user(body: UserIn, db: Session = Depends(get_db), admin: User = Depends(ADMIN)):
        if db.scalar(select(User).where(User.username == body.username)):
            raise HTTPException(409, "username taken")
        u = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
        db.add(u)
        db.flush()
        svc.audit(db, "create_user", admin.user_id, new_user=u.user_id, role=u.role)
        db.commit()
        return {"user_id": u.user_id, "username": u.username, "role": u.role}

    @app.patch("/api/users/{user_id}")
    def update_user(user_id: int, body: UserPatch, db: Session = Depends(get_db), admin: User = Depends(ADMIN)):
        u = get_or_404(db, User, user_id, "user")
        if u.user_id == admin.user_id and (body.is_active is False or body.role not in (None, "admin")):
            raise HTTPException(422, "you cannot disable or demote yourself")
        if body.role is not None:
            u.role = body.role
        if body.is_active is not None:
            u.is_active = body.is_active
        if body.password:
            u.password_hash = hash_password(body.password)
        svc.audit(db, "update_user", admin.user_id, target=user_id, role=body.role, is_active=body.is_active,
                  password_changed=bool(body.password))
        db.commit()
        return {"user_id": u.user_id, "username": u.username, "role": u.role, "is_active": u.is_active}

    # -------------------------------------------------------------- cameras / topology
    @app.get("/api/cameras")
    def list_cameras(db: Session = Depends(get_db), _=Depends(ANY)):
        return [_cam(c) for c in db.scalars(select(Camera).order_by(Camera.camera_id))]

    @app.get("/api/cameras/{camera_id}")
    def get_camera(camera_id: int, db: Session = Depends(get_db), _=Depends(ANY)):
        return _cam(get_or_404(db, Camera, camera_id, "camera"))

    @app.post("/api/cameras", status_code=201)
    def add_camera(body: CameraIn, db: Session = Depends(get_db), admin: User = Depends(ADMIN)):
        check_camera(db, body)
        c = Camera(**body.model_dump())
        db.add(c)
        db.flush()
        svc.audit(db, "camera_add", admin.user_id, camera_id=c.camera_id)
        db.commit()
        return _cam(c)

    @app.put("/api/cameras/{camera_id}")
    def update_camera(camera_id: int, body: CameraIn, db: Session = Depends(get_db), admin: User = Depends(ADMIN)):
        c = get_or_404(db, Camera, camera_id, "camera")
        check_camera(db, body, camera_id)
        for k, v in body.model_dump().items():
            setattr(c, k, v)
        svc.audit(db, "camera_update", admin.user_id, camera_id=camera_id)
        db.commit()
        return _cam(c)

    @app.delete("/api/cameras/{camera_id}", status_code=204)
    def delete_camera(camera_id: int, db: Session = Depends(get_db), admin: User = Depends(ADMIN)):
        c = get_or_404(db, Camera, camera_id, "camera")
        if db.scalar(select(func.count()).where(Sighting.camera_id == camera_id)):
            raise HTTPException(409, "camera has sightings; set status 'disabled' instead")
        for l in db.scalars(select(CameraLink).where((CameraLink.cam_a == camera_id) | (CameraLink.cam_b == camera_id))):
            db.delete(l)
        db.delete(c)
        svc.audit(db, "camera_delete", admin.user_id, camera_id=camera_id)
        db.commit()

    @app.get("/api/camera-links")
    def list_links(db: Session = Depends(get_db), _=Depends(ANY)):
        return [_link(l) for l in db.scalars(select(CameraLink).order_by(CameraLink.link_id))]

    @app.post("/api/camera-links", status_code=201)
    def upsert_link(body: LinkIn, db: Session = Depends(get_db), admin: User = Depends(ADMIN)):
        if body.cam_a == body.cam_b or body.max_travel_sec < body.avg_travel_sec:
            raise HTTPException(422, "need two different cameras and max_travel_sec >= avg_travel_sec")
        for cid in (body.cam_a, body.cam_b):
            get_or_404(db, Camera, cid, "camera")
        a, b = sorted((body.cam_a, body.cam_b))
        l = db.scalar(select(CameraLink).where(CameraLink.cam_a == a, CameraLink.cam_b == b)) or CameraLink(cam_a=a, cam_b=b)
        l.avg_travel_sec, l.max_travel_sec = body.avg_travel_sec, body.max_travel_sec
        db.add(l)
        db.flush()
        svc.audit(db, "link_upsert", admin.user_id, cam_a=a, cam_b=b)
        db.commit()
        return _link(l)

    @app.delete("/api/camera-links/{link_id}", status_code=204)
    def delete_link(link_id: int, db: Session = Depends(get_db), admin: User = Depends(ADMIN)):
        db.delete(get_or_404(db, CameraLink, link_id, "link"))
        svc.audit(db, "link_delete", admin.user_id, link_id=link_id)
        db.commit()

    @app.get("/api/cameras/{camera_id}/stream")
    def stream(camera_id: int, db: Session = Depends(get_db), _=Depends(ANY)):
        """MJPEG live view (use as <img src=...?token=>). Shows the tracking pipeline's annotated
        frames while it runs; otherwise the raw camera source."""
        src = get_or_404(db, Camera, camera_id, "camera").rtsp_url
        live = media_root / "live" / f"cam{camera_id}.jpg"

        def part(jpg: bytes) -> bytes:
            return b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"

        def fresh() -> bool:
            return live.exists() and time.time() - live.stat().st_mtime < 5

        def annotated():
            last = 0.0
            while fresh():
                m = live.stat().st_mtime
                if m != last:
                    try:
                        data = live.read_bytes()
                        last = m
                        yield part(data)
                    except OSError:
                        pass
                time.sleep(0.1)

        def frames():
            if fresh():
                yield from annotated()
                return
            cap = cv2.VideoCapture(src)
            delay = 1 / min(cap.get(cv2.CAP_PROP_FPS) or 10, 10)
            try:
                while True:
                    ok, img = cap.read()
                    if not ok:
                        break
                    h, w = img.shape[:2]
                    if w > 960:
                        img = cv2.resize(img, (960, int(h * 960 / w)))
                    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
                    yield part(jpg.tobytes())
                    time.sleep(delay)
                    if fresh():  # pipeline started meanwhile
                        yield from annotated()
                        return
            finally:
                cap.release()
        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")

    # -------------------------------------------------------------- persons
    @app.get("/api/persons")
    def list_persons(limit: int = Query(50, le=500), offset: int = 0, min_sightings: int = 1,
                     db: Session = Depends(get_db), _=Depends(ANY)):
        n = func.count(Sighting.sighting_id).label("n")
        rows = db.execute(select(Person, n).join(Sighting).where(Person.status == "active")
                          .group_by(Person.global_id).having(n >= min_sightings)
                          .order_by(Person.last_seen.desc()).limit(limit).offset(offset)).all()
        return [{"global_id": p.global_id, "label": p.label, "first_seen": p.first_seen,
                 "last_seen": p.last_seen, "sightings": k} for p, k in rows]

    @app.get("/api/persons/{global_id}")
    def get_person(global_id: int, db: Session = Depends(get_db), _=Depends(ANY)):
        p = get_or_404(db, Person, global_id, "person")
        snap = db.scalar(select(Sighting.snapshot_path).where(Sighting.global_id == global_id)
                         .order_by(Sighting.confidence.desc()).limit(1))
        return {"global_id": p.global_id, "label": p.label, "status": p.status, "first_seen": p.first_seen,
                "last_seen": p.last_seen, "snapshot": media_url(snap),
                "sightings": db.scalar(select(func.count()).where(Sighting.global_id == global_id))}

    @app.patch("/api/persons/{global_id}")
    def label_person(global_id: int, body: PersonPatch, db: Session = Depends(get_db), user: User = Depends(STAFF)):
        p = get_or_404(db, Person, global_id, "person")
        p.label = body.label
        svc.audit(db, "label", user.user_id, global_id=global_id, label=body.label)
        db.commit()
        return {"global_id": global_id, "label": p.label}

    @app.get("/api/persons/{global_id}/sightings")
    def person_sightings(global_id: int, db: Session = Depends(get_db), _=Depends(ANY)):
        get_or_404(db, Person, global_id, "person")
        return [sighting_out(r) for r in svc.timeline(db, global_id)]

    @app.post("/api/persons/{global_id}/merge")
    def merge(global_id: int, into: int = Query(...), db: Session = Depends(get_db), user: User = Depends(STAFF)):
        try:
            n = svc.merge_persons(db, global_id, into, user.user_id)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return {"merged_into": into, "sightings_moved": n}

    # -------------------------------------------------------------- search (FR-17/18)
    @app.post("/api/search")
    def search(image: UploadFile | None = File(None), sighting_id: int | None = Form(None),
               top_k: int = Form(10), db: Session = Depends(get_db), user: User = Depends(STAFF)):
        detector, extractor = reid_models()
        if image is not None:
            data = image.file.read()
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise HTTPException(422, "not an image")
            qdir = cfg.media_dir / "queries"
            qdir.mkdir(parents=True, exist_ok=True)
            qpath = qdir / f"{uuid.uuid4().hex}.jpg"
            cv2.imwrite(str(qpath), img)
            emb, qtype, path = svc.embed_query_image(img, detector, extractor), "image", str(qpath)
        elif sighting_id is not None:
            try:
                emb, qtype, path = svc.sighting_embedding(db, sighting_id), "feed_select", None
            except KeyError as e:
                raise HTTPException(404, str(e))
        else:
            raise HTTPException(422, "send an image or a sighting_id")
        gallery, _ = svc.load_gallery(db, extractor.name, cfg.matcher.get("gallery_size", 20))
        results = svc.search(db, gallery, emb, top_k, user.user_id, qtype, path)
        for r in results:
            snap = db.scalar(select(Sighting.snapshot_path).where(Sighting.global_id == r["global_id"])
                             .order_by(Sighting.confidence.desc()).limit(1))
            r["snapshot"] = media_url(snap)
        return results

    # -------------------------------------------------------------- match review (FR-22)
    @app.get("/api/matches/uncertain")
    def uncertain(db: Session = Depends(get_db), _=Depends(STAFF)):
        return [{"sighting_id": s.sighting_id, "global_id": s.global_id, "camera_id": s.camera_id,
                 "start": s.start_ts, "end": s.end_ts, "score": s.confidence, "candidates": s.candidates,
                 "snapshot": media_url(s.snapshot_path), "clip": media_url(s.clip_path)}
                for s in svc.uncertain_matches(db)]

    @app.post("/api/matches/{sighting_id}/{action}")
    def resolve(sighting_id: int, action: str, to: int | None = None,
                db: Session = Depends(get_db), user: User = Depends(STAFF)):
        if action not in ("confirm", "reject", "reassign"):
            raise HTTPException(404, "action must be confirm, reject or reassign")
        try:
            s = svc.resolve_match(db, sighting_id, action, to, user.user_id)
        except KeyError:
            raise HTTPException(404, f"sighting {sighting_id} not found")
        except ValueError as e:
            raise HTTPException(422, str(e))
        return {"sighting_id": s.sighting_id, "global_id": s.global_id, "status": s.match_status}

    # -------------------------------------------------------------- reports / audit / media
    @app.get("/api/reports/{global_id}")
    def report(global_id: int, start: datetime | None = None, end: datetime | None = None,
               db: Session = Depends(get_db), user: User = Depends(ANY)):
        get_or_404(db, Person, global_id, "person")
        out = cfg.media_dir / "reports" / f"G{global_id}_{int(time.time())}.csv"
        svc.export_csv(db, global_id, out, user.user_id, start, end)
        return FileResponse(out, media_type="text/csv", filename=out.name)

    @app.get("/api/audit-logs")
    def audit_logs(limit: int = Query(100, le=1000), offset: int = 0, action: str | None = None,
                   user_id: int | None = None, db: Session = Depends(get_db), _=Depends(AUDIT)):
        q = select(AuditLog).order_by(AuditLog.log_id.desc()).limit(limit).offset(offset)
        if action:
            q = q.where(AuditLog.action == action)
        if user_id:
            q = q.where(AuditLog.user_id == user_id)
        return [{"log_id": a.log_id, "user_id": a.user_id, "action": a.action, "details": a.details,
                 "timestamp": a.timestamp} for a in db.scalars(q)]

    @app.get("/api/media/{path:path}")
    def media(path: str, _=Depends(ANY)):
        f = (media_root / path).resolve()
        if not f.is_relative_to(media_root) or not f.is_file():
            raise HTTPException(404, "clip or snapshot no longer available (retention period)")
        if f.suffix == ".mp4" and "_h264" not in f.parts:
            f = browser_mp4(f)
        return FileResponse(f)

    @app.get("/api/sightings")
    def recent_sightings(after_id: int = 0, limit: int = Query(50, le=500), camera_id: int | None = None,
                         db: Session = Depends(get_db), _=Depends(ANY)):
        """Newest sightings first; poll with after_id=<largest id seen> for live updates."""
        q = (select(Sighting, Camera.name).join(Camera).where(Sighting.sighting_id > after_id)
             .order_by(Sighting.sighting_id.desc()).limit(limit))
        if camera_id:
            q = q.where(Sighting.camera_id == camera_id)
        return [{"sighting_id": s.sighting_id, "global_id": s.global_id, "camera_id": s.camera_id, "camera": cam,
                 "start": s.start_ts, "end": s.end_ts, "status": s.match_status, "score": s.confidence,
                 "snapshot": media_url(s.snapshot_path), "clip": media_url(s.clip_path),
                 "clip_offset": clip_offset(s.start_ts, s.end_ts)} for s, cam in db.execute(q)]

    @app.get("/api/stats")
    def stats(db: Session = Depends(get_db), _=Depends(ANY)):
        cnt = lambda q: db.scalar(select(func.count()).select_from(q))  # noqa: E731
        return {"persons": cnt(select(Person).where(Person.status == "active").subquery()),
                "sightings": cnt(select(Sighting).subquery()),
                "uncertain": cnt(select(Sighting).where(Sighting.match_status == "uncertain").subquery()),
                "cameras": cnt(select(Camera).subquery()),
                "cameras_online": cnt(select(Camera).where(Camera.status == "online").subquery())}

    floorplan = media_root / "floorplan.png"

    @app.get("/api/floorplan")
    def get_floorplan(_=Depends(ANY)):
        if not floorplan.exists():
            raise HTTPException(404, "no floor plan uploaded")
        return FileResponse(floorplan)

    @app.post("/api/floorplan", status_code=204)
    def put_floorplan(image: UploadFile = File(...), admin: User = Depends(ADMIN), db: Session = Depends(get_db)):
        img = cv2.imdecode(np.frombuffer(image.file.read(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise HTTPException(422, "not an image")
        media_root.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(floorplan), img)
        svc.audit(db, "floorplan_upload", admin.user_id)
        db.commit()

    @app.exception_handler(IntegrityError)
    def integrity(request: Request, exc: IntegrityError):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "conflicts with existing data: " + str(exc.orig)}, status_code=409)

    @app.get("/api/health")
    def health(request: Request):
        with request.app.state.Session() as db:
            return {"status": "ok", "persons": db.scalar(select(func.count()).select_from(Person))}

    # React build (frontend/dist) served at / so one process hosts everything
    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = (dist / path).resolve()
            if path and f.is_relative_to(dist.resolve()) and f.is_file():
                return FileResponse(f)
            if path.startswith("api/"):
                raise HTTPException(404, "not found")
            return FileResponse(dist / "index.html")

    return app


def __getattr__(name):  # lazy `uvicorn smarteye.api.app:app` without building at import in tests
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
