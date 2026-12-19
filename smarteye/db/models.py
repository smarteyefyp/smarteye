"""Relational schema (Database Design doc, section 4). Phase 1 tables only.

Portable across SQLite (development) and PostgreSQL (production).
Embedding vectors are also kept in `embeddings.vector` so the in-process
vector index can be rebuilt on start-up; with Qdrant, `vector_id` is the point ID.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer,
                        LargeBinary, String, Text, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# BIGSERIAL on Postgres, INTEGER PRIMARY KEY (autoincrement) on SQLite
BigId = BigInteger().with_variant(Integer, "sqlite")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="operator")  # admin / operator / manager
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Location(Base):
    __tablename__ = "locations"
    location_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    building: Mapped[str | None] = mapped_column(String(100))
    floor: Mapped[str | None] = mapped_column(String(20))


class Camera(Base):
    __tablename__ = "cameras"
    camera_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    rtsp_url: Mapped[str] = mapped_column(Text, nullable=False)
    location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.location_id"))
    map_x: Mapped[float | None] = mapped_column(Float)
    map_y: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="offline")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CameraLink(Base):
    __tablename__ = "camera_links"
    __table_args__ = (UniqueConstraint("cam_a", "cam_b"),)
    link_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cam_a: Mapped[int] = mapped_column(ForeignKey("cameras.camera_id"), nullable=False)
    cam_b: Mapped[int] = mapped_column(ForeignKey("cameras.camera_id"), nullable=False)
    avg_travel_sec: Mapped[int] = mapped_column(Integer)
    max_travel_sec: Mapped[int] = mapped_column(Integer)


class Person(Base):
    __tablename__ = "persons"
    global_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    label: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / merged
    sightings: Mapped[list["Sighting"]] = relationship(back_populates="person")


class Sighting(Base):
    __tablename__ = "sightings"
    __table_args__ = (
        Index("ix_sightings_global_start", "global_id", "start_ts"),
        Index("ix_sightings_camera_end", "camera_id", "end_ts"),
        Index("ix_sightings_status", "match_status"),
    )
    sighting_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    global_id: Mapped[int] = mapped_column(ForeignKey("persons.global_id"))
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.camera_id"))
    local_track_id: Mapped[int] = mapped_column(Integer)
    start_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    bbox: Mapped[list | None] = mapped_column(JSON)
    confidence: Mapped[float | None] = mapped_column(Float)
    match_status: Mapped[str] = mapped_column(String(20), default="auto")  # auto/uncertain/confirmed/rejected/new
    candidates: Mapped[list | None] = mapped_column(JSON)  # ranked [{global_id, score}] for operator review (FR-22)
    clip_path: Mapped[str | None] = mapped_column(Text)
    snapshot_path: Mapped[str | None] = mapped_column(Text)
    person: Mapped[Person] = relationship(back_populates="sightings")
    camera: Mapped[Camera] = relationship()


class Embedding(Base):
    __tablename__ = "embeddings"
    embedding_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    sighting_id: Mapped[int] = mapped_column(ForeignKey("sightings.sighting_id", ondelete="CASCADE"))
    vector_id: Mapped[str | None] = mapped_column(String(36))
    vector: Mapped[bytes | None] = mapped_column(LargeBinary)  # float32 bytes
    model: Mapped[str | None] = mapped_column(String(80))  # extractor that produced it; vectors of different models never mix
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SearchQuery(Base):
    __tablename__ = "search_queries"
    query_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.user_id"))
    query_type: Mapped[str] = mapped_column(String(20))  # image / feed_select
    image_path: Mapped[str | None] = mapped_column(Text)
    matched_global_id: Mapped[int | None] = mapped_column(ForeignKey("persons.global_id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_user_ts", "user_id", "timestamp"),)
    log_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.user_id"))
    action: Mapped[str] = mapped_column(String(50))
    details: Mapped[dict | None] = mapped_column(JSON)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
