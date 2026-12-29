"""aiohttp behind a fence. A small package of that name takes its place."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

WORKER = Path(__file__).parents[1] / "src/dock/worker"
CLIENT = "class ClientSession:\n    def __init__(self, base=None, *, trust_env=False):\n        self.base, self.trust_env = base, trust_env\n"


@pytest.mark.parametrize("fenced", ["1", ""])
def test_aiohttp_uses_the_way_out_of_a_fence(tmp_path, fenced):
    (tmp_path / "aiohttp").mkdir()
    (tmp_path / "aiohttp/__init__.py").write_text("from .client import ClientSession\n", encoding="utf-8")
    (tmp_path / "aiohttp/client.py").write_text(CLIENT, encoding="utf-8")
    code = "import _dock_way_out\n_dock_way_out.use()\nimport aiohttp\nprint(aiohttp.ClientSession('x').base, aiohttp.ClientSession().trust_env, aiohttp.ClientSession(trust_env=False).trust_env)"
    said = subprocess.run([sys.executable, "-c", code], env=os.environ | {"PYTHONPATH": f"{WORKER}{os.pathsep}{tmp_path}", "DOCK_FENCED": fenced}, capture_output=True, text=True, timeout=30)
    assert said.stdout.split() == ["x", *[str(bool(fenced))] * 2], said.stderr
