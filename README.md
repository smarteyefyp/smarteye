# SmartEye — Multi-Camera Person Tracking (Phase 1)

Pipeline: video/RTSP → YOLO person detection → ByteTrack (per camera) → OSNet Re-ID embedding
(best N frames) → cross-camera matching (appearance + camera topology + travel time) → Global ID,
sighting, snapshot and clip stored in the database.

```
smarteye/
  config.py              YAML config loader
  db/models.py           Phase 1 tables (Database Design doc §4)
  tracking/ingest.py     RTSP / file reader, FPS sampling, reconnect
  tracking/detect_track.py  YOLO detector (shared) + ByteTrack per camera
  tracking/reid.py       OSNet extractor, colour-histogram baseline
  tracking/track_buffer.py  best-frame selection, track → embedding
  tracking/matcher.py    matching engine (System Design §5.1)
  tracking/recorder.py   snapshot + clip per sighting
  tracking/pipeline.py   orchestration, time-ordered multi-camera loop, DB writes
scripts/                 run_tracking, timeline, make_demo_videos, convert_weights
config/config.yaml       cameras, links, thresholds
```

## Setup (Windows, Python 3.13)

```
python -m venv .venv
.venv\Scripts\pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\pip install -r requirements.txt
```

**OSNet (torchreid)** must be built from source on Python 3.13:
1. `git clone https://github.com/KaiyangZhou/deep-person-reid`
2. In `setup.py`: replace the `exec(...)` / `return locals()['__version__']` lines with
   `ns = {}; exec(compile(f.read(), version_file, 'exec'), ns)` / `return ns['__version__']`,
   and `ext_modules=cythonize(ext_modules)` with `ext_modules=[]` (no C++ compiler needed).
3. `.venv\Scripts\pip install cython scipy gdown && .venv\Scripts\pip install --no-build-isolation .\deep-person-reid`
4. Download a Re-ID-trained OSNet checkpoint (e.g. `osnet_x1_0` MSMT17 or Market-1501) from the
   torchreid model zoo, convert it once with `python scripts/convert_weights.py <file> models/osnet.pth`,
   and set `reid.weights: models/osnet.pth` in the config.

Without weights the pipeline uses the colour-histogram baseline (works, but weaker Re-ID).

## Run

```
.venv\Scripts\python scripts\run_tracking.py --reset          # process data/videos/cam1-3.mp4 (add --show for windows)
.venv\Scripts\python scripts\manage.py timeline               # every person's path
.venv\Scripts\python scripts\manage.py search --image p.jpg   # search by photo (or --sighting ID)
.venv\Scripts\python scripts\manage.py review                 # uncertain matches -> confirm/reject/reassign ID
.venv\Scripts\python scripts\manage.py merge SRC DST          # fix a split identity
.venv\Scripts\python scripts\manage.py export GID             # CSV movement report
.venv\Scripts\python scripts\manage.py label-sheet            # ground-truth sheet -> fill true_person
.venv\Scripts\python scripts\evaluate.py data\tracks.csv      # IDF1, pairwise and cross-camera P/R/F1
.venv\Scripts\python -m pytest
```

Set camera names, `offset_sec` (recording start relative to cam 1) and `camera_links`
(avg/max walking seconds) in `config/config.yaml`, then set `topology_required: true`.
Changing the Re-ID model needs `--reset` (embeddings of different models are never mixed).

## Backend API

```
python scripts/manage.py create-user admin --role admin
copy .env.example .env      # then set SMARTEYE_JWT_SECRET (already done locally)
uvicorn smarteye.api.app:app --reload
```
Docs at http://127.0.0.1:8000/docs (click **Authorize** to log in). Roles: admin (everything),
operator (search, review, merge, reports), manager (read, reports, audit log).
Media (`/api/media/...`) and `/api/cameras/{id}/stream` accept `?token=` for `<img>`/`<video>` tags.

## Dashboard (React)

```
python scripts/start.py           # builds dashboard if needed, serves it + API at http://127.0.0.1:8000
python scripts/start.py --track   # same, plus the tracking pipeline
```
Dev mode with hot reload: `npm run dev` (http://localhost:5173, proxies /api to :8000).
Run `scripts/run_tracking.py` alongside to get live boxes and new sightings on the dashboard.
