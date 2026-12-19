from __future__ import annotations

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from smarteye.config import Config
from smarteye.db.models import Base, Camera, CameraLink


def make_session_factory(url: str) -> sessionmaker[Session]:
    engine = create_engine(url, future=True)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk_on(conn, _):  # enforce FKs / cascades on SQLite
            conn.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


def sync_topology(db: Session, cfg: Config) -> None:
    """Upsert cameras and camera links from the config file."""
    for c in cfg.cameras:
        cam = db.get(Camera, c.id) or Camera(camera_id=c.id)
        cam.name, cam.rtsp_url = c.name, c.source
        cam.map_x, cam.map_y = c.map_xy
        db.merge(cam)
    db.flush()
    for l in cfg.links:
        a, b = sorted((l.cam_a, l.cam_b))
        link = db.scalar(select(CameraLink).where(CameraLink.cam_a == a, CameraLink.cam_b == b))
        link = link or CameraLink(cam_a=a, cam_b=b)
        link.avg_travel_sec, link.max_travel_sec = int(l.avg_travel_sec), int(l.max_travel_sec)
        db.add(link)
    db.commit()
