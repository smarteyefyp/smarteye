"""Operator-facing tracking operations (used by CLI now, FastAPI later).

search by image (FR-17) / by sighting (FR-18), timeline + CSV export (FR-19, FR-23),
review of uncertain matches (FR-22), merging Global IDs, retention, audit log (FR-24).

The running pipeline keeps its own in-memory gallery; corrections made here take effect
for matching on the pipeline's next start (live sync comes with the Redis event bus).
"""
from __future__ import annotations

import csv
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from smarteye.db.models import AuditLog, Camera, Embedding, Person, SearchQuery, Sighting
from smarteye.tracking.matcher import Gallery, GalleryEntry

log = logging.getLogger(__name__)


def to_ts(dt: datetime) -> float:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def audit(db: Session, action: str, user_id: int | None = None, **details) -> None:
    db.add(AuditLog(user_id=user_id, action=action, details=details or None))


def load_gallery(db: Session, model: str, per_person: int = 20, momentum: float = 0.8) -> tuple[Gallery, int]:
    """Rebuild the gallery from stored embeddings of `model`. Returns (gallery, next_global_id)."""
    g = Gallery(per_person, momentum)
    rows = db.execute(
        select(Sighting, Embedding.vector).join(Embedding, Embedding.sighting_id == Sighting.sighting_id)
        .join(Person, Person.global_id == Sighting.global_id)
        .where(Embedding.model == model, Person.status == "active").order_by(Sighting.end_ts)
    ).all()
    for s, vec in rows:
        g.add(GalleryEntry(s.global_id, s.camera_id, to_ts(s.start_ts), to_ts(s.end_ts),
                           np.frombuffer(vec, dtype=np.float32)), s.match_status != "uncertain")
    next_id = (db.scalar(select(func.max(Person.global_id))) or 0) + 1
    return g, next_id


# ------------------------------------------------------------------ search
def embed_query_image(image: np.ndarray, detector, extractor) -> np.ndarray:
    """Embed the largest person in an uploaded photo (whole image if none is detected)."""
    boxes = detector([image])[0]
    crop = image
    if len(boxes):
        x1, y1, x2, y2 = boxes.xyxy[np.argmax((boxes.xyxy[:, 2] - boxes.xyxy[:, 0]) *
                                              (boxes.xyxy[:, 3] - boxes.xyxy[:, 1]))].astype(int)
        crop = image[max(y1, 0):y2, max(x1, 0):x2]
    return extractor([crop])[0]


def search(db: Session, gallery: Gallery, emb: np.ndarray, top_k: int = 10, user_id: int | None = None,
           query_type: str = "image", image_path: str | None = None) -> list[dict]:
    hits = gallery.search(emb, top_k)
    results = []
    for gid, score in hits:
        p = db.get(Person, gid)
        n = db.scalar(select(func.count()).where(Sighting.global_id == gid))
        results.append({"global_id": gid, "score": round(score, 4), "sightings": n,
                        "first_seen": p.first_seen, "last_seen": p.last_seen, "label": p.label})
    db.add(SearchQuery(user_id=user_id, query_type=query_type, image_path=image_path,
                       matched_global_id=hits[0][0] if hits else None))
    audit(db, "search", user_id, query_type=query_type, top=[r["global_id"] for r in results[:3]])
    db.commit()
    return results


def sighting_embedding(db: Session, sighting_id: int) -> np.ndarray:
    vec = db.scalar(select(Embedding.vector).where(Embedding.sighting_id == sighting_id))
    if vec is None:
        raise KeyError(f"sighting {sighting_id} has no embedding")
    return np.frombuffer(vec, dtype=np.float32)


# ------------------------------------------------------------------ timeline / report
def timeline(db: Session, global_id: int) -> list[dict]:
    rows = db.execute(select(Sighting, Camera).join(Camera).where(Sighting.global_id == global_id)
                      .order_by(Sighting.start_ts)).all()
    return [{"sighting_id": s.sighting_id, "camera_id": c.camera_id, "camera": c.name,
             "map_xy": (c.map_x, c.map_y), "start": s.start_ts, "end": s.end_ts,
             "status": s.match_status, "score": s.confidence, "clip": s.clip_path,
             "snapshot": s.snapshot_path} for s, c in rows]


def export_csv(db: Session, global_id: int, path: str | Path, user_id: int | None = None,
               start: datetime | None = None, end: datetime | None = None) -> Path:
    rows = [r for r in timeline(db, global_id)
            if (start is None or to_ts(r["end"]) >= start.timestamp())
            and (end is None or to_ts(r["start"]) <= end.timestamp())]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["sighting_id", "camera_id", "camera", "start", "end", "status",
                                          "score", "clip", "snapshot"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    audit(db, "export", user_id, global_id=global_id, rows=len(rows))
    db.commit()
    return path


# ------------------------------------------------------------------ corrections
def uncertain_matches(db: Session) -> list[Sighting]:
    return list(db.scalars(select(Sighting).where(Sighting.match_status == "uncertain")
                           .order_by(Sighting.start_ts)))


def _new_person(db: Session, s: Sighting) -> int:
    gid = (db.scalar(select(func.max(Person.global_id))) or 0) + 1
    db.add(Person(global_id=gid, first_seen=s.start_ts, last_seen=s.end_ts))
    db.flush()
    return gid


def _refresh_person(db: Session, gid: int) -> None:
    p = db.get(Person, gid)
    first, last = db.execute(select(func.min(Sighting.start_ts), func.max(Sighting.end_ts))
                             .where(Sighting.global_id == gid)).one()
    if first is None:
        p.status = "merged"
    else:
        p.first_seen, p.last_seen = first, last


def resolve_match(db: Session, sighting_id: int, action: str, target_gid: int | None = None,
                  user_id: int | None = None) -> Sighting:
    """action: confirm (keep link) | reject (split into a new person) | reassign (move to target_gid)."""
    s = db.get(Sighting, sighting_id)
    if s is None:
        raise KeyError(sighting_id)
    old = s.global_id
    if action == "confirm":
        s.match_status = "confirmed"
    elif action == "reject":
        s.global_id, s.match_status = _new_person(db, s), "rejected"
    elif action == "reassign":
        if target_gid is None or db.get(Person, target_gid) is None:
            raise ValueError("reassign needs an existing target global id")
        s.global_id, s.match_status = target_gid, "confirmed"
    else:
        raise ValueError(action)
    db.flush()
    for gid in {old, s.global_id}:
        _refresh_person(db, gid)
    audit(db, "confirm_match", user_id, sighting_id=sighting_id, decision=action, from_gid=old, to_gid=s.global_id)
    db.commit()
    return s


def merge_persons(db: Session, src: int, dst: int, user_id: int | None = None) -> int:
    """Operator correction: two Global IDs are the same person. Returns sightings moved."""
    if src == dst or db.get(Person, src) is None or db.get(Person, dst) is None:
        raise ValueError("need two different existing global ids")
    n = db.execute(update(Sighting).where(Sighting.global_id == src).values(global_id=dst)).rowcount
    db.get(Person, src).status = "merged"
    _refresh_person(db, dst)
    audit(db, "merge", user_id, src=src, dst=dst, sightings=n)
    db.commit()
    return n


def apply_retention(db: Session, days: int = 30) -> int:
    """Delete sightings, embeddings, clips and snapshots older than `days` (audit logs are kept)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    old = list(db.scalars(select(Sighting).where(Sighting.end_ts < cutoff)))
    for s in old:
        for p in (s.clip_path, s.snapshot_path):
            if p:
                Path(p).unlink(missing_ok=True)
    ids = [s.sighting_id for s in old]
    if ids:
        db.execute(delete(Embedding).where(Embedding.sighting_id.in_(ids)))
        db.execute(delete(Sighting).where(Sighting.sighting_id.in_(ids)))
    # persons left without sightings
    orphan = select(Person.global_id).where(~select(Sighting.sighting_id)
                                            .where(Sighting.global_id == Person.global_id).exists())
    for gid in db.scalars(orphan).all():
        if not db.scalar(select(func.count()).where(SearchQuery.matched_global_id == gid)):
            db.delete(db.get(Person, gid))
    audit(db, "retention", None, days=days, deleted=len(ids))
    db.commit()
    return len(ids)
