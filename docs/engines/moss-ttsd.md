# Engine spec: MOSS-TTSD (not built)

Status: specified 2026-12-11 and stubbed in `src/podcaster/engines/moss_ttsd.py`, which is not
registered. The first download and test run happen on the 24 GB+ desktop; a 16 GB laptop is too small.

## Why

MOSS-TTSD-v1.0 from OpenMOSS is a dialogue model: it renders a whole two-speaker
conversation in one call, takes the same `[S1]`/`[S2]` tags podcaster scripts use, and clones
each speaker from a reference clip. Its developers' TTSD-eval puts it first. One independent
paper (SCENA, arXiv 2606.19325) also puts it first on naturalness: UTMOS 3.76 against 3.58 for
VibeVoice-7B, and 3.45 against about 2.5 with in-the-wild reference clips. Turn-taking and
prosody across turns are what per-turn engines like Kokoro cannot do.

## Verified facts (2026-12-11)

- mlx-audio 0.6.7, the version podcaster pins, ships `mlx_audio/tts/models/moss_tts`. Its
  README lists `OpenMOSS-Team/MOSS-TTSD-v1.0`, and model type `moss_tts_delay` loads through
  it. Per-speaker cloning takes one `--ref_audio`/`--ref_text` pair per speaker.
- Models, from the Hugging Face API:

| Repo | Format | Size | Notes |
|---|---|---|---|
| `OpenMOSS-Team/MOSS-TTSD-v1.0` | bf16 | 16.7 GB, 21 files | Apache-2.0 per the model card |
| `mlx-community/MOSS-TTSD-v1.0-MLX-8bit` | 8-bit | 8.9 GB | every file under `mlx-int8/`, so the repo id alone does not load (the snapshot root has no config.json) |
| `actnowai/MOSS-TTSD-v1.0-MLX-8bit` | 8-bit | 10.9 GB | root layout; its `codec.safetensors` is not picked up by mlx-audio's tokenizer lookup |
| `OpenMOSS-Team/MOSS-Audio-Tokenizer` | safetensors | 7.1 GB | the audio tokenizer every MOSS-TTSD build above falls back to |

- The tokenizer: mlx-audio reads `audio_tokenizer_pretrained_name_or_path` from the model's
  config.json; none of the builds above sets it, so it falls back to
  `OpenMOSS-Team/MOSS-Audio-Tokenizer`. A tokenizer inside the model folder is used only from
  `<model>/audio_tokenizer/`, or the root when its config.json has `encoder_kwargs` and
  `decoder_kwargs`.
- Memory: about 8.9 GB of 8-bit weights plus 7.1 GB of tokenizer weights, so about 16 GB
  resident before activations. It cannot run on a 16 GB Mac. The resident figure for the
  registry needs a measured run.

## Decisions the user must make first

1. **Namespace.** AGENTS.md makes any model outside `mlx-community/` an ask-first decision. The
   tokenizer is outside it in every case, and so is the 8-bit build that loads by repo id
   (actnowai). The alternatives are an exception for `OpenMOSS-Team/` (and actnowai), or a
   loadable `mlx-community/` conversion of both the model and the tokenizer.
2. **Which model build**, after the namespace ruling.

## Design

The registry today assumes one call per turn: `render_turn(text, voice, out_wav, ...)`, then
`stitch()` joins the turns with the gap plan. MOSS-TTSD renders a whole dialogue per call.

- **A second engine capability.** An engine module may define
  `render_dialogue(turns, voices, out_wav, sample_rate, model_id, hosts) -> Path`. The render
  calls it when the engine defines it and both hosts use that engine. Otherwise it renders turn
  by turn as now. No other engine changes.
- **Chunking.** One call per script section (the `# q:` outline splits it), so one call never
  runs past the model's length limit and a failure costs one section. Sections are stitched with
  the existing gap plan's section gap.
- **Voices.** Each host needs a reference clip and its transcript, like Higgs:
  `moss_ref_audio` and `moss_ref_text` in `voices/voices.toml`, confined to the show folder by
  `load_config` like `higgs_ref_audio`.
- **Registry entry.** `min_memory_gb` 24 until measured, and `resident_gb` from the first
  measured fixture render on the desktop, rounded up. `default_model` and `extra_repos` (the
  tokenizer) feed `podgen download`.
- **Gates.** Unchanged, since the gates check only the script.
- **Offline.** It loads through `engines.mlx_load_model`, so it never reaches the network, and a
  missing model or tokenizer is refused naming `podgen download --engine moss_ttsd`.

## Desktop runbook

1. Pull `main` and install the release: `uv tool install --reinstall git+...@v<version>`.
2. Get the namespace ruling. Then fetch the chosen model and tokenizer: scan them, and put
   them in the Hugging Face cache.
3. Build `render_dialogue` in `moss_ttsd.py` and register the engine with `min_memory_gb=24`.
4. `podgen render --fixture --engine moss_ttsd`, measuring peak memory (`/usr/bin/time -l`),
   and set `resident_gb` from it.
5. Compare against Kokoro and Higgs on the same script, by ear and with the render log's RTF.
