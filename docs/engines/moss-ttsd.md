# Engine spec: MOSS-TTSD (not built)

Status: specified 2026-12-11 and stubbed in `src/podcaster/engines/moss_ttsd.py`, which is not
registered. The first download and test run happen on the Studio (a 64 GB Mac); a 16 GB Mac is too small.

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
  `render_dialogue(turns, voices, out_wav, sample_rate, model_id, revision, hosts) -> Path`.
  - `turns` is a list of `script_format.Turn`, `voices` maps `S1`/`S2` to `voice_for()`'s
    value, `hosts` is the config's host tables, and `revision` is the pinned commit.
  - It writes 16-bit mono wav at the model's own rate, like `render_turn`, and render.py calls
    it with stdout sent to stderr, as it does `render_turn`.
  - The render calls it only when the engine defines it and both hosts use that engine. A
    render that mixes engines across hosts renders turn by turn as now. No other engine changes.
- **Chunking.** One call per script section, where each `# q:` line starts a section
  (`script_format.section_starts`), so a failure costs one section.
  - A script with no `# q:` lines is one call. The model's length limit is measured in step 4
    of the runbook, and a longer section is split at a turn boundary.
  - Sections are joined with the gap plan's `section_ms` (`[render.gaps]` in config.toml).
    Inside one call the model sets its own turn timing.
- **Voices.** Each host needs a reference clip and its transcript, like Higgs:
  `moss_ref_audio` and `moss_ref_text` in `voices/voices.toml`. render.py handles
  `higgs_ref_audio` in two places, the confinement in `load_config` and the `voices/` prefix
  in `load_voice_pool`, and both need the moss key added.
- **Registry entry.** `min_memory_gb` 24 until measured; `resident_gb` from the first measured
  fixture render on the Studio, rounded up to the next whole GB. `default_model` and
  `extra_repos` (the tokenizer) feed `podgen download`.
- **Pins.** The model and the tokenizer each get an entry in `engines.PINNED_REVISIONS`.
  - `podgen download` points each repo's `refs/main` at its pin, so mlx-audio's by-name
    tokenizer load gets the pinned files, as it does for the Higgs codec.
  - `download.py` and `load_config` refuse any repo outside `mlx-community/`. The namespace
    ruling decides whether that check gains an exception or the models get `mlx-community/`
    conversions.
  - A build whose files sit in a subfolder (`mlx-int8/`) also needs `mlx_load_model` to load
    from that folder of the snapshot, which it cannot do today.
- **Gates.** Unchanged, since the gates check only the script.
- **Offline.** It loads through `engines.mlx_load_model`, so it never reaches the network, and a
  missing model is refused naming `podgen download --engine moss_ttsd`. A missing tokenizer
  fails inside mlx-audio's own load, and turning that into the same refusal is part of the build.
- **Before the ruling.** `render_dialogue` dispatch in render.py, the moss voice keys and their
  tests need no model and no download, so they can be built on the Air first.

## Runbook on the Studio (the 64 GB Mac)

1. Install the latest release with the README's Install commands, `-c` included.
2. Get the namespace ruling. Then fetch the chosen model and tokenizer: scan them, and put
   them in the Hugging Face cache.
3. Build `render_dialogue` in `moss_ttsd.py` and register the engine with `min_memory_gb=24`.
4. `podgen render --fixture --engine moss_ttsd`, measuring peak memory (`/usr/bin/time -l`),
   and set `resident_gb` from it.
5. Compare against Kokoro and Higgs on the same script, by ear and with the render log's RTF.
