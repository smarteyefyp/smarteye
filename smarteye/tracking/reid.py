"""Re-ID embedding extractors (FR-12).

`OSNetExtractor`  - OSNet via torchreid, 512-d (design doc choice).
`ColorExtractor`  - HSV colour-histogram baseline: no deep model needed; useful for
                    tests/CPU demos and as an evaluation baseline for the report.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)


def l2n(x: np.ndarray) -> np.ndarray:
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-12)


class ColorExtractor:
    dim = 512
    name = "color-hist-v1"

    def __call__(self, crops: list[np.ndarray]) -> np.ndarray:
        out = []
        for c in crops:
            hsv = cv2.cvtColor(cv2.resize(c, (64, 128)), cv2.COLOR_BGR2HSV)
            parts = []
            for stripe in np.array_split(hsv, 4, axis=0):  # 4 horizontal body stripes x 128 bins
                h = cv2.calcHist([stripe], [0, 1], None, [16, 8], [0, 180, 0, 256]).ravel()
                parts.append(h / (h.sum() + 1e-12))
            out.append(np.sqrt(np.concatenate(parts)))  # Hellinger kernel -> cosine friendly
        return l2n(np.asarray(out, dtype=np.float32))


class OSNetExtractor:
    """OSNet from torchreid. `weights` must be a Re-ID checkpoint (e.g. trained on Market-1501/MSMT17)
    saved in the modern zip format; convert legacy model-zoo files once with scripts/convert_weights.py."""

    MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)

    def __init__(self, model_name: str = "osnet_x1_0", weights: str | None = None, device: str = "cpu"):
        import torch
        from torchreid import models  # lazy: heavy import
        if not weights:
            raise FileNotFoundError("reid.weights not set")
        self.torch = torch
        self.device = "cpu" if device == "cpu" else f"cuda:{device}" if device.isdigit() else device
        self.model = models.build_model(model_name, num_classes=1, pretrained=False)
        state = torch.load(weights, map_location="cpu", weights_only=True)  # safe: tensors only
        state = state.get("state_dict", state)
        state = {k.removeprefix("module."): v for k, v in state.items() if not k.startswith(("classifier", "module.classifier"))}
        missing, _ = self.model.load_state_dict(state, strict=False)
        if [m for m in missing if not m.startswith("classifier")]:
            raise ValueError(f"weights do not match {model_name}: missing {missing[:3]}...")
        self.model.eval().to(self.device)
        self.dim = 512
        self.name = f"{model_name}:{Path(weights).stem}"

    def __call__(self, crops: list[np.ndarray]) -> np.ndarray:
        x = np.stack([cv2.cvtColor(cv2.resize(c, (128, 256)), cv2.COLOR_BGR2RGB) for c in crops]).astype(np.float32)
        x = ((x / 255.0 - self.MEAN) / self.STD).transpose(0, 3, 1, 2)
        with self.torch.inference_mode():
            f = self.model(self.torch.from_numpy(x).to(self.device))
        return l2n(f.cpu().numpy().astype(np.float32))


class CenteredExtractor:
    """Subtracts the mean feature of the deployment's own footage before cosine similarity.
    Raw OSNet features are non-negative, so any two people already score ~0.6; centering
    spreads different people around 0 (see `manage.py calibrate`)."""

    def __init__(self, base, mean: np.ndarray, tag: str):
        self.base, self.mean, self.dim = base, mean.astype(np.float32), base.dim
        self.name = f"{base.name}+center:{tag}"

    def __call__(self, crops: list[np.ndarray]) -> np.ndarray:
        return l2n(self.base(crops) - self.mean)


def mean_path(base_name: str) -> Path:
    from smarteye.config import ROOT
    return ROOT / "models" / f"{base_name.replace(':', '_')}_mean.npy"


def build_extractor(cfg: dict, device: str = "cpu", centered: bool = True):
    fx = None
    if cfg.get("backend", "osnet") == "osnet":
        try:
            fx = OSNetExtractor(cfg.get("model_name", "osnet_x1_0"), cfg.get("weights"), device)
        except (ImportError, FileNotFoundError, ValueError) as e:
            log.warning("OSNet unavailable (%s) - using colour-histogram Re-ID baseline", e)
    fx = fx or ColorExtractor()
    mp = mean_path(fx.name)
    if centered and mp.exists():
        mean = np.load(mp)
        fx = CenteredExtractor(fx, mean, hashlib.md5(mean.tobytes()).hexdigest()[:6])
    elif centered:
        log.warning("no feature mean for %s - run `manage.py calibrate` after a first run", fx.name)
    return fx
