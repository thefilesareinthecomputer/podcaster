"""podgen's exit codes: one table, read by the help text, the README check and every command.

Each failure a caller would handle differently has its own code. 2 is kept for a usage
error (an unknown flag, a missing argument), which is what argparse exits with.
"""

from __future__ import annotations

OK = 0
BAD_INPUT = 1  # bad script or bad config
USAGE = 2  # unknown flag, missing argument, a value outside its choices
SLOP = 3
NO_SOURCE = 4
SCRIPT_MISSING = 5
RUBRIC = 6
GROUNDING = 7
MEMORY = 8
FIRST_RENDER = 9
MODE = 10
BUSY = 11
STRUCTURE = 12
ENGINE_UNAVAILABLE = 13
DENIED = 14
DOWNLOAD_FAILED = 15
FAULT = 16  # an unexpected fault
UNSUPPORTED = 17  # not macOS on Apple Silicon
MP3_FAILED = 18  # the render finished and the wav is kept; only the mp3 encode failed
WRITER_FAILED = 19  # a model writer could not load, failed, or wrote a script that does not parse
INTERRUPTED = 130
PIPE = 141  # 128 + SIGPIPE, what a shell reports for a reader that went away

MEANINGS: dict[int, str] = {
    OK: "ok",
    BAD_INPUT: "bad script or bad config",
    USAGE: "usage error: an unknown flag, a missing argument or a value outside its choices",
    SLOP: "slop gate failed",
    NO_SOURCE: "no usable source",
    SCRIPT_MISSING: "script missing: write it (the instruction says where), then rerun",
    RUBRIC: "rubric gate failed",
    GROUNDING: "grounding gate failed",
    MEMORY: "not enough free memory for this render",
    FIRST_RENDER: "this engine has no recorded successful render yet",
    MODE: "the mode cannot run",
    BUSY: "another run holds the machine lock; wait for it to finish, then rerun",
    STRUCTURE: "structure gate failed",
    ENGINE_UNAVAILABLE: "engine unavailable: a Mac with too little installed memory (8 is free memory), no Metal device, a missing tool, or a model not downloaded",
    DENIED: "a path podgen must read or write is denied (permissions or a sandbox)",
    DOWNLOAD_FAILED: "a model download failed or could not start (network, a refused repo, HF_HUB_OFFLINE set)",
    FAULT: "unexpected fault; set PODGEN_DEBUG=1 for the traceback",
    UNSUPPORTED: "this computer is not a Mac with Apple Silicon, which podgen needs",
    MP3_FAILED: "the mp3 encode failed; the rendered wav is kept and named",
    WRITER_FAILED: "the model writer could not load, failed, or wrote a script that does not parse",
    INTERRUPTED: "interrupted with Ctrl-C",
    PIPE: "the reader of stdout went away (for example `| head`)",
}


# Every command can end with these: success, a usage error, a denied path, a fault, Ctrl-C, a closed pipe.
COMMON = (OK, USAGE, DENIED, FAULT, UNSUPPORTED, INTERRUPTED, PIPE)
GATES = (SLOP, RUBRIC, GROUNDING, STRUCTURE)
BY_COMMAND: dict[str, tuple[int, ...]] = {
    "check": (*COMMON, BAD_INPUT, MODE, *GATES),
    "render": (*COMMON, BAD_INPUT, MODE, *GATES, MEMORY, FIRST_RENDER, BUSY, ENGINE_UNAVAILABLE, MP3_FAILED),
    "write": (*COMMON, BAD_INPUT, NO_SOURCE, SCRIPT_MISSING, MODE, BUSY, WRITER_FAILED),
    "download": (*COMMON, BAD_INPUT, DOWNLOAD_FAILED),
    "info": (*COMMON, BAD_INPUT),
    "init": (*COMMON, BAD_INPUT),
    "shows": COMMON,
}
BY_COMMAND["run"] = tuple(dict.fromkeys(BY_COMMAND["write"] + BY_COMMAND["render"]))


def help_table(command: str | None = None) -> str:
    """The exit codes as help text, one per line: all of them, or the ones `command` can return."""
    codes = set(BY_COMMAND[command]) if command else set(MEANINGS)
    return "exit codes:\n" + "\n".join(f"  {code:>3}  {text}" for code, text in MEANINGS.items() if code in codes)
