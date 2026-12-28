"""Runs a web server of an agent on Linux, and ends it with all it started when agent-dock is gone, however that happens.

    python _dock_served.py command ...

agent-dock holds our input open. On Windows its job object does this. Only the standard library.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading


def main() -> None:
    try:
        program = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
    except OSError as error:
        print(f"{sys.argv[1]} could not be started: {error.strerror}", file=sys.stderr)
        sys.exit(127)

    def watch() -> None:
        sys.stdin.buffer.read()  # until agent-dock closes it, or is gone
        os.killpg(0, signal.SIGKILL)

    threading.Thread(target=watch, daemon=True).start()
    code = program.wait()
    sys.stdout.flush()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.killpg(0, signal.SIGTERM)  # what it left behind
    os._exit(code if code >= 0 else 128 - code)  # the thread holds the input, so Python could not end in the usual way


if __name__ == "__main__":
    main()
