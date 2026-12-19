"""Run the Phase 1 tracking pipeline on the cameras in config/config.yaml.

    python scripts/run_tracking.py                 # process all cameras
    python scripts/run_tracking.py --show          # with live windows
    python scripts/run_tracking.py --reset         # wipe the database first
"""
import argparse
import logging
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smarteye.config import load_config  # noqa: E402
from smarteye.tracking.pipeline import TrackingPipeline  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--reset", action="store_true", help="delete the SQLite database and saved media before running")
    ap.add_argument("--max-seconds", type=float, default=None)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cfg = load_config(a.config) if a.config else load_config()
    if a.reset and cfg.database_url.startswith("sqlite:///"):
        Path(cfg.database_url[len("sqlite:///"):]).unlink(missing_ok=True)
        shutil.rmtree(cfg.media_dir, ignore_errors=True)
    stats = TrackingPipeline(cfg, show=a.show).run(max_seconds=a.max_seconds)
    print("done:", stats)
