"""Module entry point so ``python -m vdg`` works equivalently to the ``vdg`` script.

On Windows we proactively switch stdout/stderr to UTF-8 because the legacy
cp949 / cp1252 console codecs reject characters like em-dashes and Korean
file names that we routinely emit (help text, paths, audit log lines).
"""

from __future__ import annotations

import sys


def _force_utf8_streams() -> None:
    if sys.platform != "win32":
        return
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            # Stream is detached or non-reconfigurable (e.g. captured in tests).
            pass


_force_utf8_streams()

from vdg.cli import app  # noqa: E402 — must run after stream reconfig


if __name__ == "__main__":
    app()
