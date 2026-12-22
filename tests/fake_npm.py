"""Stands in for npm: "installs" the stand-in for Claude, or fails when there is a file `broken` in the folder of the test."""

import sys
from pathlib import Path

from samples import fake_programs

asked = sys.argv[1:]
prefix = Path(asked[asked.index("--prefix") + 1])
note = prefix.parents[2] / "npm.txt"  # state/programs/.new-claude-x
note.write_text(" ".join(asked), encoding="utf-8")
if (note.parent / "broken").exists():
    sys.exit("npm error code E404\nnpm error 404 Not Found - no such package\n")
(prefix / "node_modules").mkdir()
fake_programs(prefix / "node_modules" / ".bin", "claude-agent-acp")
