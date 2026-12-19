"""Create two synthetic 'camera' videos for an end-to-end smoke test.

The people in Ultralytics' bundled bus.jpg appear in cam1 from 1-6 s, then in cam2
from 20-25 s (cam1 -> cam2 travel ~14 s, inside the 60 s link window). Expected
result: each person gets one Global ID seen in both cameras.
Replace with real recorded footage for evaluation.
"""
import sys
from pathlib import Path

import cv2
import numpy as np
import ultralytics

ROOT = Path(__file__).resolve().parent.parent
FPS, W, H = 25, 960, 720


def make(path: Path, visible: tuple[float, float], total: float, flip: bool):
    img = cv2.imread(str(Path(ultralytics.__file__).parent / "assets" / "bus.jpg"))
    img = cv2.resize(img, (int(img.shape[1] * H / img.shape[0]), H))
    if flip:
        img = cv2.flip(img, 1)  # different viewpoint-ish
    bg = np.full((H, W, 3), 90, np.uint8)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    for i in range(int(total * FPS)):
        t = i / FPS
        if visible[0] <= t <= visible[1]:
            dx = int((t - visible[0]) * 20)  # slow pan
            x0 = min(dx, img.shape[1] - W)
            frame = img[:, x0:x0 + W].copy()
            if frame.shape[1] < W:
                frame = cv2.copyMakeBorder(frame, 0, 0, 0, W - frame.shape[1], cv2.BORDER_CONSTANT, value=(90,) * 3)
        else:
            frame = bg
        out.write(frame)
    out.release()


if __name__ == "__main__":
    d = ROOT / "data" / "videos"
    d.mkdir(parents=True, exist_ok=True)
    make(d / "cam1.mp4", (1, 6), 10, flip=False)
    make(d / "cam2.mp4", (20, 25), 28, flip=True)
    print("written to", d, file=sys.stderr)
