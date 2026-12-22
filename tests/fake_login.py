"""Stands in for `claude`: opens the "browser", and is signed in once the test has put a file `finished` in its folder."""

import os
import subprocess
import sys
import time
from pathlib import Path

assert sys.argv[1:] == ["auth", "login"], sys.argv
folder = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
folder.mkdir(exist_ok=True)
(folder / "pid").write_text(str(os.getpid()), encoding="utf-8")
if (folder / "broken").exists():
    sys.exit("no")
print("a secret for nobody", file=sys.stderr, flush=True)
if "BROWSER" in os.environ:
    subprocess.run([os.environ["BROWSER"], "https://example.test/sign-in?a=1&b=it's"], check=True)
while not (folder / "finished").exists():
    time.sleep(0.05)
(folder / ".credentials.json").write_text("{}", encoding="utf-8")
