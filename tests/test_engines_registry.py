import sys
import unittest
from pathlib import Path
from unittest import mock

from podcaster import engines
from podcaster.engines import apple, higgs


class Registry(unittest.TestCase):
    def test_16gb_machine_gets_apple_and_kokoro_only(self):
        self.assertEqual(engines.available_on_this_machine(memory_gb=16), ["apple", "kokoro"])

    def test_64gb_machine_gets_everything(self):
        self.assertEqual(engines.available_on_this_machine(memory_gb=64), ["apple", "kokoro", "higgs"])

    def test_higgs_refuses_on_16gb_naming_the_need(self):
        with self.assertRaises(engines.EngineUnavailable) as ctx:
            engines.load("higgs", memory_gb=16)
        self.assertIn("about 24GB", str(ctx.exception))

    def test_unknown_engine_names_the_choices(self):
        with self.assertRaises(engines.EngineUnavailable) as ctx:
            engines.load("elevenlabs", memory_gb=64)
        self.assertIn("apple", str(ctx.exception))

    def test_registry_does_not_import_mlx(self):
        self.assertNotIn("mlx_audio", sys.modules)
        self.assertNotIn("mlx", sys.modules)


class Unavailable(unittest.TestCase):
    """A machine that cannot run an engine refuses with the reason, never a traceback."""

    def test_mlx_without_a_metal_device_is_engine_unavailable(self):
        # The ImportError mlx raises under a sandbox that denies IOKit, measured 2026-12-11.
        no_metal = ImportError("[metal::load_device] No Metal device available.")
        # hold_offline is covered in test_cli_contract.Offline; another test may already have
        # imported huggingface_hub online in this process, which it would rightly refuse.
        with (
            mock.patch.object(engines, "hold_offline"),
            mock.patch.object(engines.guard, "cap_mlx_memory", side_effect=no_metal),
        ):
            with self.assertRaises(engines.EngineUnavailable) as ctx:
                engines.mlx_load_model("kokoro")
        self.assertIn("kokoro", str(ctx.exception))
        self.assertIn("No Metal device", str(ctx.exception))

    def test_apple_without_ffmpeg_names_the_tool_and_the_fix(self):
        with mock.patch.object(apple.shutil, "which", side_effect=lambda t: None if t == "ffmpeg" else "/usr/bin/say"):
            with self.assertRaises(engines.EngineUnavailable) as ctx:
                apple.render_turn("hello", "Zoe", Path("unused.wav"), 24000)
        self.assertIn("ffmpeg", str(ctx.exception))
        self.assertIn("brew install ffmpeg", str(ctx.exception))


class MossStub(unittest.TestCase):
    def test_the_unbuilt_engine_is_not_offered_and_refuses_naming_its_spec(self):
        from podcaster.engines import moss_ttsd

        self.assertNotIn("moss_ttsd", engines.ENGINES)
        with self.assertRaises(engines.EngineUnavailable) as ctx:
            moss_ttsd.render_turn("hi", "voices/s1.wav", Path("unused.wav"), 24000)
        self.assertIn("docs/engines/moss-ttsd.md", str(ctx.exception))


class HiggsChunking(unittest.TestCase):
    def test_packs_whole_sentences_under_the_cap(self):
        text = "One two three. Four five six! Seven eight nine? Ten."
        self.assertEqual(higgs.chunk_text(text, max_chars=32), ["One two three. Four five six!", "Seven eight nine? Ten."])

    def test_short_turn_is_one_chunk(self):
        self.assertEqual(higgs.chunk_text("Just one line."), ["Just one line."])

    def test_oversized_sentence_stands_alone(self):
        long = "word " * 80
        self.assertEqual(higgs.chunk_text(f"Short. {long.strip()}. End.", max_chars=50), ["Short.", long.strip() + ".", "End."])

    def test_voice_is_the_reference_clip_path(self):
        self.assertEqual(higgs.voice_for({"higgs_ref_audio": "voices/s1.wav"}), "voices/s1.wav")


if __name__ == "__main__":
    unittest.main()
