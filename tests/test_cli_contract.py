"""The command-line contract: help, exit codes, streams, dry runs, JSON, and the offline hold.

Everything runs in-process against a temporary show. No test loads a model, renders audio or
reaches the network: engines are stand-ins, and every huggingface_hub call is patched.
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import support
from podcaster import cli, download, engines, exits, guard, info, paths, pipeline, render

FIXTURE = support.FIXTURE


def run_cli(argv):
    """cli.main(argv) with stdout and stderr captured. SystemExit (help, usage) becomes a code."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def no_lock(*_a, **_k):
    raise AssertionError("the machine lock must not be taken here")


class RefusingEngine:
    def voice_for(self, host_cfg):
        return "v"

    def render_turn(self, *a, **k):
        raise AssertionError("no turn may render here")


class ShowCase(unittest.TestCase):
    """One temporary show and output folder for the whole class."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.show = cls.root / "show"
        paths.init_show(cls.show)
        shutil.copy(support.SOURCE, cls.show / "in" / "notes.md")
        cls.out = cls.root / "out"

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()


class Help(unittest.TestCase):
    COMMANDS = ("write", "check", "render", "run", "download", "info", "init", "shows")

    def test_every_command_helps_with_examples_and_never_takes_the_lock(self):
        with mock.patch.object(guard, "single_instance", no_lock):
            for command in self.COMMANDS:
                code, out, err = run_cli([command, "--help"])
                self.assertEqual(code, 0, f"{command}: {err}")
                self.assertIn("examples:", out, command)
                self.assertIn(f"podgen {command}", out, command)

    def test_the_top_level_help_lists_every_command_and_the_exit_codes(self):
        code, out, _ = run_cli(["--help"])
        self.assertEqual(code, 0)
        for command in self.COMMANDS:
            self.assertIn(command, out)
        self.assertIn("13  engine unavailable", out)
        self.assertIn("PODGEN_HOME", out)

    def test_an_unknown_top_level_flag_is_a_usage_error_on_stderr(self):
        code, out, err = run_cli(["--bogus"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("--bogus", err)

    def test_an_engine_outside_the_registry_is_refused_with_the_choices(self):
        code, _, err = run_cli(["render", "--fixture", "--engine", "elevenlabs"])
        self.assertEqual(code, 2)
        self.assertIn("kokoro", err)


class ExitCodes(unittest.TestCase):
    def test_codes_are_unique_and_two_means_usage_only(self):
        codes = [v for k, v in vars(exits).items() if k.isupper() and isinstance(v, int)]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(exits.USAGE, 2)
        self.assertEqual(exits.ENGINE_UNAVAILABLE, 13)
        self.assertEqual(set(codes), set(exits.MEANINGS))

    def test_the_readme_table_lists_exactly_the_codes_podgen_uses(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        section = readme.split("### Exit codes", 1)[1].split("\n### ", 1)[0]
        listed = {int(line.split("|")[1]) for line in section.splitlines() if line[:2] == "| " and line.split("|")[1].strip().isdigit()}
        self.assertEqual(listed, set(exits.MEANINGS))

    def test_an_unexpected_fault_is_named_and_coded_and_debug_shows_the_traceback(self):
        boom = RuntimeError("boom")
        with mock.patch.object(render, "main", side_effect=boom), mock.patch.dict(os.environ, {"PODGEN_DEBUG": ""}):
            code, out, err = run_cli(["render", "--fixture"])
        self.assertEqual(code, exits.FAULT)
        self.assertIn("unexpected error: RuntimeError: boom", err)
        self.assertIn("PODGEN_DEBUG=1", err)
        with mock.patch.object(render, "main", side_effect=boom), mock.patch.dict(os.environ, {"PODGEN_DEBUG": "1"}):
            with self.assertRaises(RuntimeError):
                cli.main(["render", "--fixture"])

    def test_a_refused_path_is_14_naming_the_path(self):
        denied = PermissionError(13, "Operation not permitted", "/somewhere/out")
        with mock.patch.object(render, "main", side_effect=denied):
            code, _, err = run_cli(["render", "--fixture"])
        self.assertEqual(code, exits.DENIED)
        self.assertIn("/somewhere/out", err)

    def test_ctrl_c_is_130(self):
        with mock.patch.object(render, "main", side_effect=KeyboardInterrupt):
            code, _, err = run_cli(["render", "--fixture"])
        self.assertEqual(code, 130)
        self.assertIn("interrupted", err)

    def test_a_lock_folder_that_cannot_be_created_is_14_naming_podgen_home(self):
        with tempfile.TemporaryDirectory() as d:
            locked_dir = Path(d) / "ro"
            locked_dir.mkdir(mode=0o500)
            lock = locked_dir / "state" / "podgen.lock"
            try:
                with mock.patch.object(guard, "LOCK_FILE", lock):
                    code, _, err = run_cli(["render", "--fixture", "--engine", "apple"])
            finally:
                locked_dir.chmod(0o700)
        self.assertEqual(code, exits.DENIED)
        self.assertIn(str(lock), err)
        self.assertIn("PODGEN_HOME", err)


class Check(ShowCase):
    def _check(self, argv):
        with (
            mock.patch.object(guard, "single_instance", no_lock),
            mock.patch.object(engines, "load", side_effect=AssertionError("check loads no engine")),
            mock.patch.object(render, "slop_gate", return_value=(True, "slop gate: 0 finding(s)")),
        ):
            return run_cli(["check", "--show", str(self.show), *argv])

    def test_the_fixture_passes_every_gate_one_line_each(self):
        code, out, _ = self._check(["--fixture"])
        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines(),
            ["structure passed", "slop passed", "rubric passed", "grounding skipped (mode briefing)"],
        )

    def test_json_reports_every_gate_even_after_one_fails(self):
        script = self.root / "no-spine.md"
        text = FIXTURE.read_text(encoding="utf-8").replace("# spine:", "# not a spine:")
        script.write_text(text, encoding="utf-8")
        code, out, _ = self._check(["--script", str(script), "--json"])
        self.assertEqual(code, exits.RUBRIC)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertEqual(data["exit_code"], exits.RUBRIC)
        self.assertEqual(set(data["gates"]), {"structure", "slop", "rubric", "grounding"})
        self.assertEqual(data["gates"]["rubric"]["result"], "failed")

    def test_a_missing_script_is_bad_input(self):
        code, out, err = self._check(["--script", str(self.root / "nope.md")])
        self.assertEqual(code, exits.BAD_INPUT)
        self.assertEqual(out, "")
        self.assertIn("bad script", err)


class RenderDryRun(ShowCase):
    def test_it_plans_without_a_lock_a_model_or_a_file(self):
        out_dir = self.root / "dry-out"
        with (
            mock.patch.object(guard, "single_instance", no_lock),
            mock.patch.object(engines, "load", return_value=RefusingEngine()),
            mock.patch.object(render, "slop_gate", return_value=(True, "skipped")),
            mock.patch.object(render, "free_memory_bytes", return_value=512 * render.GIB),
        ):
            code, out, _ = run_cli(
                ["render", "--show", str(self.show), "--fixture", "--engine", "kokoro", "--out", str(out_dir), "--dry-run"]
            )
        self.assertEqual(code, 0)
        plan = json.loads(out)
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["first_render_gate"], "fixture")
        self.assertEqual([Path(p).suffix for p in plan["would_write"]], [".wav", ".mp3", ".md", ".json"])
        self.assertFalse(out_dir.exists())


class ChattyEngine:
    """An engine whose library prints to stdout, as mlx-audio does when it builds a pipeline."""

    def voice_for(self, host_cfg):
        return "v"

    def render_turn(self, text, voice, out_wav, sample_rate, **kwargs):
        import wave

        print("Creating new KokoroPipeline for language: a")
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(b"\x00\x00" * 400)


class RenderStdout(ShowCase):
    def test_stdout_is_only_the_json_log_whatever_the_engine_prints(self):
        with (
            mock.patch.object(engines, "load", return_value=ChattyEngine()),
            mock.patch.object(render, "slop_gate", return_value=(True, "skipped")),
            mock.patch.object(render, "free_memory_bytes", return_value=512 * render.GIB),
            mock.patch.object(render, "to_mp3", return_value=None),
            mock.patch.object(render, "normalize_loudness", return_value=None),
        ):
            code, out, err = run_cli(
                ["render", "--show", str(self.show), "--fixture", "--engine", "kokoro", "--out", str(self.root / "chatty")]
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["engine"], "kokoro")
        self.assertIn("Creating new KokoroPipeline", err)


class WriteStep(ShowCase):
    def test_json_on_a_missing_script_is_the_instruction_and_exit_5_with_no_lock(self):
        with mock.patch.object(guard, "single_instance", no_lock):
            code, out, _ = run_cli(
                ["write", "--show", str(self.show), "--source", str(self.show / "in"), "--date", "1999-01-01", "--json"]
            )
        self.assertEqual(code, exits.SCRIPT_MISSING)
        data = json.loads(out)
        self.assertFalse(data["exists"])
        self.assertTrue(data["script"].endswith("1999-01-01-A.md"))
        self.assertGreater(data["budget_words"], 0)
        self.assertIn("frontmatter", data)

    def test_without_json_stdout_stays_empty_until_the_script_exists(self):
        with mock.patch.object(guard, "single_instance", no_lock):
            code, out, err = run_cli(
                ["write", "--show", str(self.show), "--source", str(self.show / "in"), "--date", "1999-01-02"]
            )
        self.assertEqual(code, exits.SCRIPT_MISSING)
        self.assertEqual(out, "")
        self.assertIn("script missing", err)

    def test_run_dry_run_hands_the_render_a_dry_run_and_takes_no_lock(self):
        script = self.show / "scripts" / "1999-01-03-A.md"
        shutil.copy(FIXTURE, script)
        with mock.patch.object(guard, "single_instance", no_lock), mock.patch.object(render, "run", return_value=0) as rendered:
            code, _, _ = run_cli(
                ["run", "--show", str(self.show), "--source", str(self.show / "in"), "--date", "1999-01-03", "--dry-run", "--first-render-ok"]
            )
        self.assertEqual(code, 0)
        (args,), _ = rendered.call_args
        self.assertIn("--dry-run", args)
        self.assertIn("--first-render-ok", args)


class Offline(unittest.TestCase):
    def test_hold_offline_sets_the_switches(self):
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.dict(sys.modules, {"huggingface_hub.constants": None}):
            sys.modules.pop("huggingface_hub.constants")
            engines.hold_offline()
            for key, value in engines.OFFLINE_ENV.items():
                self.assertEqual(os.environ[key], value)

    def test_a_hub_already_imported_online_is_refused(self):
        online = types.SimpleNamespace(HF_HUB_OFFLINE=False)
        with mock.patch.dict(os.environ, {}), mock.patch.dict(sys.modules, {"huggingface_hub.constants": online}):
            with self.assertRaises(engines.EngineUnavailable) as ctx:
                engines.hold_offline()
        self.assertIn("could reach the network", str(ctx.exception))

    @staticmethod
    def _fake_mlx_audio(load_model) -> dict:
        """sys.modules entries that stand in for mlx-audio, with `load_model` as its loader."""
        fake = types.ModuleType("mlx_audio.tts.utils")
        fake.load_model = load_model
        return {"mlx_audio": types.ModuleType("mlx_audio"), "mlx_audio.tts": types.ModuleType("mlx_audio.tts"), "mlx_audio.tts.utils": fake}

    def test_a_model_missing_from_the_cache_names_the_download_command(self):
        from huggingface_hub.errors import LocalEntryNotFoundError

        def load_model(repo, revision=None):
            raise LocalEntryNotFoundError("not cached")

        modules = self._fake_mlx_audio(load_model)
        with (
            mock.patch.dict(sys.modules, modules),
            mock.patch.object(engines, "hold_offline"),
            mock.patch.object(engines.guard, "cap_mlx_memory"),
        ):
            with self.assertRaises(engines.EngineUnavailable) as ctx:
                engines.mlx_load_model("kokoro")("mlx-community/Kokoro-82M-bf16")
        self.assertIn("podgen download --engine kokoro", str(ctx.exception))

    def test_kokoro_loads_the_pinned_commit(self):
        from podcaster.engines import kokoro

        asked = []

        def load_model(repo, revision=None):
            asked.append((repo, revision))
            raise RuntimeError("stop after the load call")

        modules = self._fake_mlx_audio(load_model)
        with (
            mock.patch.dict(sys.modules, modules),
            mock.patch.object(engines, "hold_offline"),
            mock.patch.object(engines.guard, "cap_mlx_memory"),
            mock.patch.object(kokoro, "_MODEL", None),
        ):
            with self.assertRaises(RuntimeError):
                kokoro.render_turn("hello", "af_heart", Path("unused.wav"), 24000)
        self.assertEqual(asked, [("mlx-community/Kokoro-82M-bf16", engines.PINNED_REVISIONS["mlx-community/Kokoro-82M-bf16"])])


class Download(ShowCase):
    KOKORO = ("mlx-community/Kokoro-82M-bf16", "engine kokoro", engines.PINNED_REVISIONS["mlx-community/Kokoro-82M-bf16"])

    def test_the_default_is_what_the_hosts_render_with_at_the_pinned_commit(self):
        cfg = render.load_config(self.show / "config.toml")
        self.assertEqual(download.wanted(cfg, None, None), [self.KOKORO])
        higgs = download.wanted(cfg, ["higgs"], None)
        self.assertEqual([r for r, _, _ in higgs], ["mlx-community/higgs-audio-v2-3B-mlx-q8", "mlx-community/higgs-audio-v2-tokenizer"])
        self.assertTrue(all(len(rev) == 40 for _, _, rev in higgs))
        self.assertEqual(download.wanted(cfg, ["apple"], None), [])

    def test_a_config_model_without_a_commit_is_refused_naming_the_key(self):
        cfg = render.load_config(self.show / "config.toml")
        cfg["render"]["kokoro_model"] = "mlx-community/Kokoro-82M-8bit"
        with self.assertRaises(KeyError) as ctx:
            download.wanted(cfg, None, None)
        self.assertIn("[render] kokoro_revision", ctx.exception.args[0])
        cfg["render"]["kokoro_revision"] = "0" * 40
        self.assertEqual(download.wanted(cfg, None, None), [("mlx-community/Kokoro-82M-8bit", "engine kokoro", "0" * 40)])

    def test_a_branch_or_tag_name_is_not_a_pin(self):
        cfg = render.load_config(self.show / "config.toml")
        for name in ("main", "v1.0", "a71e4d38"):
            cfg["render"]["kokoro_revision"] = name
            with self.subTest(revision=name), self.assertRaises(KeyError) as ctx:
                download.wanted(cfg, None, None)
            self.assertIn("full 40-character commit hash", ctx.exception.args[0])

    def _download(self, argv, snapshot):
        with mock.patch("huggingface_hub.snapshot_download", side_effect=snapshot), mock.patch.dict(os.environ, {"HF_HUB_OFFLINE": ""}):
            return run_cli(["download", "--show", str(self.show), *argv])

    def test_dry_run_only_reads_the_cache_at_the_pinned_commit(self):
        from huggingface_hub.errors import LocalEntryNotFoundError

        calls = []

        def snapshot(repo, revision=None, allow_patterns=None, local_files_only=False):
            calls.append((revision, local_files_only))
            raise LocalEntryNotFoundError("not cached")

        code, out, _ = self._download(["--dry-run", "--json"], snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(self.KOKORO[2], True)])
        self.assertEqual(json.loads(out)["repos"][0]["status"], "would download")

    def test_a_fetch_takes_the_pinned_commit_and_points_main_at_it(self):
        from huggingface_hub import constants

        fetched = []

        def snapshot(repo, revision=None, allow_patterns=None, local_files_only=False):
            fetched.append((revision, local_files_only))
            return str(self.root / "snap")

        cache = self.root / "hf-cache"
        with mock.patch.object(constants, "HF_HUB_CACHE", str(cache)):
            code, _, _ = self._download([], snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(fetched, [(self.KOKORO[2], True), (self.KOKORO[2], False)])
        self.assertEqual((cache / "models--mlx-community--Kokoro-82M-bf16" / "refs" / "main").read_text(), self.KOKORO[2])

    def test_a_failed_fetch_is_15_naming_the_repo(self):
        from huggingface_hub.errors import LocalEntryNotFoundError

        def snapshot(repo, revision=None, allow_patterns=None, local_files_only=False):
            if local_files_only:
                raise LocalEntryNotFoundError("not cached")
            raise OSError("network is unreachable")

        code, out, err = self._download([], snapshot)
        self.assertEqual(code, exits.DOWNLOAD_FAILED)
        self.assertIn("mlx-community/Kokoro-82M-bf16 failed", err)
        self.assertIn("failed", out)

    def test_no_code_or_pickle_is_fetched(self):
        self.assertFalse({"*.py", "*.pth"} & set(download.ALLOW_PATTERNS))

    def test_an_offline_environment_refuses_to_fetch(self):
        with mock.patch.dict(os.environ, {"HF_HUB_OFFLINE": "1"}):
            code, _, err = run_cli(["download", "--show", str(self.show)])
        self.assertEqual(code, exits.DOWNLOAD_FAILED)
        self.assertIn("unset it", err)


class Info(ShowCase):
    def test_json_names_where_each_setting_came_from_and_creates_nothing(self):
        default = self.root / "never-created"
        with (
            mock.patch.object(paths, "DEFAULT_SHOW", default),
            mock.patch.dict(os.environ, {paths.SHOW_ENV: ""}),
            mock.patch.object(engines, "machine_memory_gb", return_value=16),
            mock.patch.object(download, "cached", return_value=None),
        ):
            code, out, _ = run_cli(["info", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["show"]["from"], "default")
        self.assertFalse(data["show"]["config_exists"])
        self.assertFalse(data["engines"]["higgs"]["runs_on_this_mac"])
        self.assertFalse(default.exists())


class ConfigErrors(ShowCase):
    """A config that cannot be used is exit 1 naming the file and the fix, never exit 16."""

    def _show_with(self, text: str) -> Path:
        show = Path(tempfile.mkdtemp(dir=self.root))
        paths.init_show(show)
        (show / "config.toml").write_text(text, encoding="utf-8")
        return show

    def test_invalid_toml_names_the_file(self):
        show = self._show_with("[render\n")
        code, _, err = run_cli(["check", "--show", str(show), "--fixture"])
        self.assertEqual(code, exits.BAD_INPUT)
        self.assertIn("is not valid TOML", err)

    def test_a_missing_key_is_named(self):
        template = (paths.TEMPLATE / "config.toml").read_text(encoding="utf-8")
        show = self._show_with(template.replace("sample_rate", "sample_rate_typo"))
        with mock.patch.object(engines, "load", return_value=RefusingEngine()):
            code, _, err = run_cli(["render", "--show", str(show), "--fixture", "--dry-run"])
        self.assertEqual(code, exits.BAD_INPUT)
        self.assertIn("[render] sample_rate", err)

    def test_a_missing_config_names_podgen_init(self):
        code, _, err = run_cli(["check", "--show", str(self.root / "no-show"), "--fixture"])
        self.assertEqual(code, exits.BAD_INPUT)
        self.assertIn("podgen init", err)

    def test_an_unreadable_config_is_14(self):
        show = self._show_with((paths.TEMPLATE / "config.toml").read_text(encoding="utf-8"))
        (show / "config.toml").chmod(0o000)
        try:
            code, _, err = run_cli(["check", "--show", str(show), "--fixture"])
        finally:
            (show / "config.toml").chmod(0o600)
        self.assertEqual(code, exits.DENIED)
        self.assertIn("config.toml", err)

    def test_run_hands_the_render_the_config_it_was_given(self):
        alt = self.show / "alt.toml"
        shutil.copy(self.show / "config.toml", alt)
        shutil.copy(FIXTURE, self.show / "scripts" / "1999-02-01-A.md")
        with mock.patch.object(render, "run", return_value=0) as rendered:
            code, _, _ = run_cli(
                ["run", "--config", str(alt), "--source", str(self.show / "in"), "--date", "1999-02-01", "--dry-run"]
            )
        self.assertEqual(code, 0)
        (args,), _ = rendered.call_args
        self.assertEqual(args[args.index("--config") + 1], str(alt.resolve()))

    def test_write_refuses_render_only_flags_naming_where_they_belong(self):
        code, _, err = run_cli(["write", "--show", str(self.show), "--source", str(self.show / "in"), "--engine", "kokoro"])
        self.assertEqual(code, 2)
        self.assertIn("podgen write never renders", err)

    def test_info_with_a_config_that_is_not_a_file_is_a_usage_error(self):
        code, _, err = run_cli(["info", "--config", str(self.root / "typo.toml")])
        self.assertEqual(code, 2)
        self.assertIn("typo.toml", err)

    def test_a_date_that_is_not_a_date_is_a_usage_error(self):
        code, _, err = run_cli(["write", "--show", str(self.show), "--source", str(self.show / "in"), "--date", "2026-13-40"])
        self.assertEqual(code, 2)
        self.assertIn("YYYY-MM-DD", err)

    def test_write_prints_only_the_path_once_the_script_exists(self):
        script = self.show / "scripts" / "1999-02-02-A.md"
        shutil.copy(FIXTURE, script)
        code, out, _ = run_cli(["write", "--show", str(self.show), "--source", str(self.show / "in"), "--date", "1999-02-02"])
        self.assertEqual(code, 0)
        self.assertEqual(Path(out.strip()), script.resolve())

    def test_each_help_lists_only_the_codes_its_command_can_return(self):
        self.assertNotIn(" 13  ", exits.help_table("check"))
        self.assertNotIn("  3  slop", exits.help_table("download"))
        self.assertIn(" 13  ", exits.help_table("render"))


class Platform(unittest.TestCase):
    def test_another_platform_is_refused_at_startup_naming_why(self):
        for system, machine in (("win32", "AMD64"), ("linux", "x86_64"), ("darwin", "x86_64")):
            with self.subTest(system=system, machine=machine), mock.patch.object(cli.sys, "platform", system), mock.patch.object(cli.platform, "machine", return_value=machine):
                code, out, err = run_cli(["check", "--fixture"])
                self.assertEqual(code, exits.UNSUPPORTED)
                self.assertEqual(out, "")
                self.assertIn("macOS with Apple Silicon", err)
                self.assertIn(machine, err)

    def test_help_and_version_still_answer_there(self):
        with mock.patch.object(cli.sys, "platform", "win32"), mock.patch.object(cli.platform, "machine", return_value="AMD64"):
            for argv in (["--help"], ["--version"], ["check", "--help"]):
                with self.subTest(argv=argv):
                    code, out, _ = run_cli(argv)
                    self.assertEqual(code, 0)
                    self.assertTrue(out)


class InitAndShows(unittest.TestCase):
    def test_init_dry_run_lists_and_creates_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "new"
            code, out, _ = run_cli(["init", str(target), "--dry-run"])
            self.assertEqual(code, 0)
            self.assertIn(f"would create {target / 'config.toml'}", out)
            self.assertFalse(target.exists())

    def test_shows_on_a_missing_folder_is_a_usage_error(self):
        code, out, err = run_cli(["shows", "/nonexistent-podgen-parent"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("is not a folder", err)


if __name__ == "__main__":
    unittest.main()
