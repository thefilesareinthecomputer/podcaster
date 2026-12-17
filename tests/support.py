"""Shared test setup: a throwaway show and marker folder, so no test touches the real ones.

Importing this module points $PODGEN_SHOW at a temporary show scaffolded from the packaged
template, and the first-render markers at a temporary folder. unittest discovery imports
every test module before running any test, so one import anywhere covers the whole run;
each module that drives a main() imports it anyway, so it holds when run on its own.
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

_tmp = Path(tempfile.mkdtemp(prefix="podgen-test-"))
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)

# Before podcaster is imported: paths.py reads PODGEN_HOME once, so the lock and the markers
# of a run that imports this module first land in the temporary folder.
os.environ["PODGEN_HOME"] = str(_tmp / "home")

from podcaster import guard, paths, render  # noqa: E402

TEMPLATE = paths.TEMPLATE
FIXTURE = paths.FIXTURE
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Whichever module imported podcaster first, the lock never lands in the real home.
guard.LOCK_FILE = _tmp / "home" / "podgen.lock"

SHOW = _tmp / "show"
paths.init_show(SHOW)
os.environ[paths.SHOW_ENV] = str(SHOW)

# A grounded render only opens sources under the show or under home, and a checkout can sit
# anywhere, so the test source lives inside the test show.
SOURCE = SHOW / "in" / "short-source.md"
shutil.copy(FIXTURES / "short-source.md", SOURCE)

MARKERS = _tmp / "markers"
paths.FIRST_RENDER_DIR = MARKERS
render.FIRST_RENDER_DIR = MARKERS


@contextmanager
def show_at(root: Path | None = None):
    """Make `root`, or a fresh folder, a show scaffolded from the template and the default show.

    Yields the show's scripts folder, resolved, which is where the pipeline looks for and names
    scripts.
    """
    root = Path(tempfile.mkdtemp(dir=_tmp)) if root is None else root
    paths.init_show(root)
    with mock.patch.dict(os.environ, {paths.SHOW_ENV: str(root)}):
        yield (root / "scripts").resolve()


def run_main(main, argv: list[str]) -> tuple[int, str, str]:
    """`main(argv)` with stdout and stderr captured. Returns (exit code, stdout, stderr)."""
    import contextlib
    import io

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
    return int(code or 0), out.getvalue(), err.getvalue()


def fixture_script(head: list[str] = (), marks: dict[int, str] | None = None) -> str:
    """The packaged fixture script with `head` lines after its spine and a comment line above chosen turns.

    `marks` maps a turn's index (0 is the first turn) to the full comment line placed directly
    above it, which is how a script marks where a section opens.
    """
    marks = marks or {}
    out: list[str] = []
    turn = 0
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.startswith("[S"):
            if turn in marks:
                out.append(marks[turn])
            turn += 1
        out.append(line)
        if line.startswith("# spine:"):
            out.extend(head)
    return "\n".join(out) + "\n"
