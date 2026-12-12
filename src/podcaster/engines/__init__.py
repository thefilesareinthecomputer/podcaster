"""Engine registry. Engines are imported lazily so tests run without mlx or a model."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from dataclasses import dataclass

from podcaster import guard


class EngineUnavailable(RuntimeError):
    """The engine cannot run on this machine. The message says why and where it runs."""


@dataclass(frozen=True)
class EngineSpec:
    """One engine's registry entry.

    `min_memory_gb` is the machine size the engine is gated at. `resident_gb` is an
    estimate of the peak resident memory one render holds on this engine, used by
    render.py's preflight. The apple and kokoro figures are estimates; higgs is gated at
    the size it has been measured on and keeps a deliberately conservative resident figure,
    since the preflight refusing a render that would have fit is the cheaper mistake.
    """

    name: str
    module: str
    min_memory_gb: int
    note: str
    resident_gb: float
    # The Hugging Face repo `render.<name>_model` defaults to, and any repo the engine loads
    # beside it. `podgen download` fetches these; a render never does. Empty for an engine
    # with no model.
    default_model: str = ""
    extra_repos: tuple[str, ...] = ()


HIGGS_CODEC_REPO = "mlx-community/higgs-audio-v2-tokenizer"

ENGINES: dict[str, EngineSpec] = {
    "apple": EngineSpec("apple", "podcaster.engines.apple", 0, "macOS `say`, installed Apple neural voices", 0.5),
    "kokoro": EngineSpec(
        "kokoro",
        "podcaster.engines.kokoro",
        8,
        "Kokoro 82M via mlx-audio",
        2.0,
        default_model="mlx-community/Kokoro-82M-bf16",
    ),
    "higgs": EngineSpec(
        "higgs",
        "podcaster.engines.higgs",
        24,
        "Higgs Audio v2 3B via mlx-audio, voices cloned from reference clips",
        16.0,
        default_model="mlx-community/higgs-audio-v2-3B-mlx-q8",
        # mlx-audio's Higgs loader pulls its audio codec from this repo on every load.
        extra_repos=(HIGGS_CODEC_REPO,),
    ),
}

# Set before huggingface_hub is imported: it reads them once, at import. Offline, every
# snapshot_download a library makes resolves from the local cache, so a render never asks
# huggingface.co whether a newer revision exists. Downloads happen only in `podgen download`.
OFFLINE_ENV = {"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1"}


def hold_offline() -> None:
    """Hold Hugging Face libraries offline for the rest of this process, or raise saying why not.

    huggingface_hub reads its offline switch when first imported, so if something imported it
    earlier with the network allowed, setting the variable now would change nothing. That is
    refused rather than trusted."""
    os.environ.update(OFFLINE_ENV)
    hub = sys.modules.get("huggingface_hub.constants")
    if hub is not None and not hub.HF_HUB_OFFLINE:
        raise EngineUnavailable(
            "huggingface_hub was imported before podgen could hold it offline, so a model load "
            "could reach the network; this is a podgen bug, please report it"
        )


# The commit of each default model repo podgen runs. `podgen download` fetches exactly these and
# every load asks for them, so an update to a model repo never changes a render; a new commit
# arrives only with a podgen release that changes this table.
PINNED_REVISIONS = {
    # rendered and tested on 2026-12-11
    "mlx-community/Kokoro-82M-bf16": "a71e4d38b236d968966a2002c4c895dbd12b1c3c",
    # each repo's main on 2026-12-12; the first Higgs render on a 24 GB Mac confirms them
    "mlx-community/higgs-audio-v2-3B-mlx-q8": "cada83e51fe3f49186b51738599827d6fc7850f6",
    HIGGS_CODEC_REPO: "175578e703e743eb93f5bdcb0e695892521d7734",
    # the template's [writer] mlx_lm_model, main on 2026-12-12
    "mlx-community/Qwen3.8-27B-OptiQ-4bit": "d14b2bd031a6017cb36e1946ccb4f92f10b85a78",
}


def model_id(name: str, cfg: dict) -> str:
    """The repo this engine loads: `render.<name>_model` in the show's config, else the default."""
    return cfg.get("render", {}).get(f"{name}_model") or ENGINES[name].default_model


def pinned(repo: str, configured: str | None = None) -> str | None:
    """The commit to fetch and load for `repo`: the config's own revision, else podgen's pin.

    None means nobody pinned it, which `podgen download` refuses (a config naming its own
    model must name its commit too)."""
    return configured or PINNED_REVISIONS.get(repo)


def model_revision(name: str, cfg: dict) -> str | None:
    """The commit of this engine's model: `render.<name>_revision`, else podgen's pin."""
    return pinned(model_id(name, cfg), cfg.get("render", {}).get(f"{name}_revision"))


def not_downloaded(engine: str, error: Exception) -> EngineUnavailable:
    """The refusal for a model or voice that is not in the local cache."""
    return EngineUnavailable(
        f"{engine}: a model file is not in the local Hugging Face cache ({type(error).__name__}: {error}). "
        f"Renders never download; run: podgen download --engine {engine}"
    )


def mlx_load_model(engine: str):
    """Hold Hugging Face offline, cap mlx memory, and return a loader that refuses by name.

    mlx needs a Metal device. Under a sandbox that denies IOKit, or in a headless or
    virtualized session, importing it raises ImportError ("No Metal device available"). That
    is this machine being unable to run the engine, so it is EngineUnavailable with the
    reason, not a traceback. A model missing from the cache is the same refusal, naming the
    download command."""
    hold_offline()
    try:
        guard.cap_mlx_memory()
        from huggingface_hub.errors import LocalEntryNotFoundError
        from mlx_audio.tts.utils import load_model
    except ImportError as e:
        raise EngineUnavailable(f"{engine} needs mlx with a Metal device and it could not load here: {e}") from e

    def load(repo: str, revision: str | None = None):
        try:
            return load_model(repo, revision=revision)
        except LocalEntryNotFoundError as e:
            raise not_downloaded(engine, e) from e

    return load


def machine_memory_gb() -> int:
    out = subprocess.run([guard.SYSCTL, "-n", "hw.memsize"], capture_output=True, text=True, check=True, timeout=guard.SYSTEM_TOOL_TIMEOUT_S)
    return int(out.stdout.strip()) // (1024**3)


def available_on_this_machine(memory_gb: int | None = None) -> list[str]:
    mem = machine_memory_gb() if memory_gb is None else memory_gb
    return [name for name, spec in ENGINES.items() if spec.min_memory_gb <= mem]


def load(name: str, memory_gb: int | None = None):
    """Return the engine module, or raise EngineUnavailable with a plain reason.

    Checks installed memory against the engine's minimum machine size. Free memory is not
    checked here: importing the module loads no weights, and render.py's preflight checks free
    memory against every engine's `resident_gb` plus headroom before the first turn renders."""
    if name not in ENGINES:
        raise EngineUnavailable(f"unknown engine {name!r}; choose from {', '.join(ENGINES)}")
    spec = ENGINES[name]
    mem = machine_memory_gb() if memory_gb is None else memory_gb
    if spec.min_memory_gb > mem:
        raise EngineUnavailable(
            f"{name} needs a machine with about {spec.min_memory_gb}GB unified memory and this one has {mem}GB. {spec.note}. "
            f"Use an engine this Mac runs ({', '.join(available_on_this_machine(mem))}), or render on a larger Mac"
        )
    return importlib.import_module(spec.module)
