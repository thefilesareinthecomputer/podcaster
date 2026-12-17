"""Kokoro 82M through mlx-audio. The model loads once per process, offline.

The model and its voices come from the local Hugging Face cache, filled by `podgen download`.
"""

from __future__ import annotations

import wave
from pathlib import Path

from podcaster.engines import ENGINES, mlx_load_model, not_downloaded, pinned
from podcaster.guard import release_mlx_cache

_MODEL = None
_MODEL_ID = None


def _model(model_id: str, revision: str | None):
    global _MODEL, _MODEL_ID
    if _MODEL is None or _MODEL_ID != (model_id, revision):
        _MODEL = mlx_load_model("kokoro")(model_id, revision)
        _MODEL_ID = (model_id, revision)
    return _MODEL


def render_turn(
    text: str,
    voice: str,
    out_wav: Path,
    sample_rate: int,
    model_id: str | None = None,
    revision: str | None = None,
    speed: float = 1.0,
    **_: object,
) -> Path:
    """Write `text` in `voice` to `out_wav` as 16-bit mono wav at the model's own sample rate."""
    import numpy as np

    repo = model_id or ENGINES["kokoro"].default_model
    model = _model(repo, pinned(repo, revision))
    from huggingface_hub.errors import LocalEntryNotFoundError  # after _model: it holds the hub offline first

    chunks = []
    rate = sample_rate
    # Kokoro voice ids start with the language pipeline letter: a = American English, b = British English.
    lang_code = voice[0] if voice[:1] in ("a", "b") else "a"
    try:
        # Each voice is its own file in the model repo, looked up on first use.
        for result in model.generate(text, voice=voice, speed=speed, lang_code=lang_code, split_pattern=r"\n+"):
            chunks.append(np.asarray(result.audio, dtype=np.float32))
            rate = int(result.sample_rate)
    except LocalEntryNotFoundError as e:
        raise not_downloaded("kokoro", e) from e
    release_mlx_cache()
    audio = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())
    return out_wav


def voice_for(speaker_cfg: dict) -> str:
    return speaker_cfg["kokoro_voice"]
