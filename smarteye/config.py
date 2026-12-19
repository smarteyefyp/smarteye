"""Configuration loading (YAML -> plain dataclasses)."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class CameraCfg:
    id: int
    name: str
    source: str
    map_xy: tuple[float, float] = (0.0, 0.0)
    offset_sec: float = 0.0   # recorded files: start time relative to the other cameras


@dataclass
class LinkCfg:
    cam_a: int
    cam_b: int
    avg_travel_sec: float
    max_travel_sec: float


@dataclass
class Config:
    database_url: str
    media_dir: Path
    ingest: dict
    detector: dict
    tracker: dict
    reid: dict
    matcher: dict
    recorder: dict
    api: dict = field(default_factory=dict)
    cameras: list[CameraCfg] = field(default_factory=list)
    links: list[LinkCfg] = field(default_factory=list)


def _resolve(path: str) -> str:
    """Make relative file paths absolute against the project root; leave URLs alone."""
    if "://" in path:
        return path
    p = Path(path)
    return str(p if p.is_absolute() else ROOT / p)


def load_env(path: Path = ROOT / ".env") -> None:
    """Load KEY=value lines from .env into the environment (real env vars win)."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_config(path: str | Path = ROOT / "config" / "config.yaml") -> Config:
    load_env()
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    db = os.environ.get("DATABASE_URL") or raw["database_url"]
    if db.startswith("sqlite:///") and not db.startswith("sqlite:////"):
        db_file = ROOT / db[len("sqlite:///"):]
        db_file.parent.mkdir(parents=True, exist_ok=True)
        db = f"sqlite:///{db_file.as_posix()}"
    return Config(
        database_url=db,
        media_dir=Path(_resolve(raw.get("media_dir", "data/media"))),
        ingest=raw.get("ingest", {}),
        detector=raw.get("detector", {}),
        tracker=raw.get("tracker", {}),
        reid=raw.get("reid", {}),
        matcher=raw.get("matcher", {}),
        recorder=raw.get("recorder", {}),
        api=raw.get("api", {}),
        cameras=[CameraCfg(c["id"], c["name"], _resolve(c["source"]), tuple(c.get("map_xy", (0, 0))),
                           float(c.get("offset_sec", 0)))
                 for c in raw.get("cameras", [])],
        links=[LinkCfg(*l) for l in raw.get("camera_links", [])],
    )
