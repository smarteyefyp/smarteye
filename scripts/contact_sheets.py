"""One grid image per Global ID with all its snapshots, labelled '#sighting_id cam N'.

    python scripts/contact_sheets.py            -> data/sheets/G<id>.jpg
Use with data/tracks.csv: spot the odd snapshot in a grid, fix that sighting's true_person.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from sqlalchemy import select  # noqa: E402

from smarteye.config import ROOT, load_config  # noqa: E402
from smarteye.db.models import Sighting  # noqa: E402
from smarteye.db.session import make_session_factory  # noqa: E402

TW, TH, COLS = 128, 256, 10


def tile(path, label):
    img = cv2.imread(path) if path else None
    t = np.full((TH, TW, 3), 40, np.uint8)
    if img is not None:
        s = min(TW / img.shape[1], (TH - 20) / img.shape[0])
        img = cv2.resize(img, (max(1, int(img.shape[1] * s)), max(1, int(img.shape[0] * s))))
        t[20:20 + img.shape[0], (TW - img.shape[1]) // 2:(TW - img.shape[1]) // 2 + img.shape[1]] = img
    cv2.putText(t, label, (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 255, 255), 1)
    return t


if __name__ == "__main__":
    out = ROOT / "data" / "sheets"
    out.mkdir(parents=True, exist_ok=True)
    Session = make_session_factory(load_config().database_url)
    with Session() as db:
        groups = {}
        for s in db.scalars(select(Sighting).order_by(Sighting.global_id, Sighting.start_ts)):
            groups.setdefault(s.global_id, []).append(s)
    for gid, ss in groups.items():
        tiles = [tile(s.snapshot_path, f"#{s.sighting_id} c{s.camera_id}") for s in ss]
        tiles += [np.zeros_like(tiles[0])] * (-len(tiles) % COLS)
        rows = [np.hstack(tiles[i:i + COLS]) for i in range(0, len(tiles), COLS)]
        cv2.imwrite(str(out / f"G{gid}.jpg"), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"{len(groups)} sheets written to {out}")
