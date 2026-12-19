"""One-time conversion of a legacy torchreid model-zoo checkpoint to a tensors-only file.

Legacy .pth files are pickles: loading them can run arbitrary code. Only run this on a
file you downloaded yourself from the official torchreid model zoo
(https://kaiyangzhou.github.io/deep-person-reid/MODEL_ZOO).

    python scripts/convert_weights.py osnet_x1_0_msmt17.pth models/osnet_x1_0_msmt17.pth
"""
import sys
from pathlib import Path

import torch

src, dst = sys.argv[1], sys.argv[2]
ckpt = torch.load(src, map_location="cpu", weights_only=False)  # trusted source only
state = ckpt.get("state_dict", ckpt)
Path(dst).parent.mkdir(parents=True, exist_ok=True)
torch.save({k: v for k, v in state.items() if isinstance(v, torch.Tensor)}, dst)
print("saved", dst)
