"""MOSS-TTSD-v1.0 dialogue engine: specified, not built.

The design is in docs/engines/moss-ttsd.md. The engine renders a whole [S1]/[S2] dialogue per
call through mlx-audio's moss_tts model, cloning each host from a reference clip. It is not in
engines.ENGINES, so `--engine` does not offer it. Building it starts with the user's ruling on
the model namespace and a first measured render on a 24 GB+ machine; the spec has the runbook.
"""

from __future__ import annotations

from pathlib import Path

from podcaster.engines import EngineUnavailable

SPEC = "docs/engines/moss-ttsd.md"


def _not_built() -> EngineUnavailable:
    return EngineUnavailable(f"moss_ttsd is specified in {SPEC} and not built yet; use kokoro, higgs or apple")


def render_dialogue(turns: list, voices: dict, out_wav: Path, sample_rate: int, **_: object) -> Path:
    """Render every turn of a dialogue section to one wav. Not built."""
    raise _not_built()


def render_turn(text: str, voice: str, out_wav: Path, sample_rate: int, **_: object) -> Path:
    """The per-turn interface every engine has. Not built."""
    raise _not_built()


def voice_for(speaker_cfg: dict) -> str:
    return speaker_cfg["moss_ref_audio"]
