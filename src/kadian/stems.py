"""Split music into drums, bass, other and vocals with Demucs (htdemucs), for the beat map.
Optional: `pip install "kadian[stems]"` (pulls in PyTorch). The first run downloads the model."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import media
from .i18n import tr

SR = 44100


def separate(src, out_dir, model_name: str = "htdemucs") -> list[str]:
    try:
        import torch
        from demucs.apply import apply_model
        from demucs.pretrained import get_model
    except ImportError as e:
        raise SystemExit(tr('Stem separation needs Demucs: pip install "kadian[stems]"', '拆轨需要 Demucs：pip install "kadian[stems]"')) from e
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wav = media.load_audio(src, SR, channels=2).T.astype(np.float32)
    model = get_model(model_name)
    model.eval()
    x = torch.from_numpy(np.ascontiguousarray(wav))
    ref = x.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    device = "cuda" if torch.cuda.is_available() else "cpu"
    with torch.no_grad():
        y = apply_model(model, ((x - mean) / std)[None], device=device, split=True, overlap=0.25, progress=False)[0]
    y = y * std + mean
    written = []
    for name, track in zip(model.sources, y):
        p = out / f"{name}.wav"
        media.write_wav(p, track.cpu().numpy().T.astype(np.float64), SR)
        written.append(str(p))
    return written
