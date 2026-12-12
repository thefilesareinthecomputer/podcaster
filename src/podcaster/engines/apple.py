"""Apple neural voices through macOS `say`. Renders one turn to a wav at the requested sample rate."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from podcaster.engines import EngineUnavailable

TURN_TIMEOUT_S = 300  # one turn speaks in seconds; past five minutes `say` or ffmpeg is stuck

# What each tool is for and how to get it, for the refusal when one is not on PATH.
TOOLS = {
    "say": "macOS speech synthesis; it ships with macOS, so check PATH includes /usr/bin",
    "ffmpeg": "converts the AIFF from `say` to wav; install it with `brew install ffmpeg`",
}


def render_turn(text: str, voice: str, out_wav: Path, sample_rate: int, rate_wpm: int = 175, **_: object) -> Path:
    """Write `text` spoken by `voice` to `out_wav`. Uses `say` to AIFF, then ffmpeg to mono wav."""
    for tool, why in TOOLS.items():
        if shutil.which(tool) is None:
            raise EngineUnavailable(f"apple needs `{tool}` on PATH and it is not there: {why}")
    aiff = out_wav.with_suffix(".aiff")
    subprocess.run(["say", "-v", voice, "-r", str(rate_wpm), "-o", str(aiff), text], check=True, timeout=TURN_TIMEOUT_S)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(aiff), "-ac", "1", "-ar", str(sample_rate), str(out_wav)],
        check=True,
        timeout=TURN_TIMEOUT_S,
    )
    aiff.unlink(missing_ok=True)
    return out_wav


def voice_for(speaker_cfg: dict) -> str:
    return speaker_cfg["apple_voice"]
