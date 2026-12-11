"""The release version check in .github/scripts/version_bump.py, run in-process."""

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("version_bump", REPO / ".github" / "scripts" / "version_bump.py")
version_bump = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(version_bump)


class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls._tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _pyproject(self, name: str, version: str) -> Path:
        path = self.dir / f"{name}.toml"
        path.write_text(f'[project]\nname = "podcaster"\nversion = "{version}"\n')
        return path

    def _main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = version_bump.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_a_raised_version_passes(self):
        code, out, _ = self._main("check", str(self._pyproject("a", "0.2.0")), str(self._pyproject("b", "0.3.0")))
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "version 0.2.0 -> 0.3.0")

    def test_an_unchanged_version_fails_and_says_how_to_raise_it(self):
        code, _, err = self._main("check", str(self._pyproject("a", "0.3.0")), str(self._pyproject("b", "0.3.0")))
        self.assertEqual(code, 1)
        self.assertIn("uv version --bump patch", err)

    def test_versions_compare_as_numbers_not_text(self):
        # As text "0.10.0" sorts below "0.9.0".
        code, _, _ = self._main("check", str(self._pyproject("a", "0.9.0")), str(self._pyproject("b", "0.10.0")))
        self.assertEqual(code, 0)
        code, _, _ = self._main("check", str(self._pyproject("a", "0.10.0")), str(self._pyproject("b", "0.9.9")))
        self.assertEqual(code, 1)

    def test_a_version_that_is_not_major_minor_patch_is_refused(self):
        code, _, err = self._main("show", str(self._pyproject("a", "1.0.0rc1")))
        self.assertEqual(code, 2)
        self.assertIn("not MAJOR.MINOR.PATCH", err)

    def test_a_missing_file_is_refused_by_name(self):
        code, _, err = self._main("show", str(self.dir / "nope.toml"))
        self.assertEqual(code, 2)
        self.assertIn("nope.toml", err)

    def test_show_reads_the_repo_version(self):
        code, out, _ = self._main("show", str(REPO / "pyproject.toml"))
        self.assertEqual(code, 0)
        self.assertRegex(out.strip(), r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
