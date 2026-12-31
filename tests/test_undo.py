"""Command-change undo snapshots and revert behavior."""

import asyncio
import json
import sys
import types
from pathlib import Path

import _dock_undo
from dock import kinds, terminal
from dock.keys import keys
from dock.undo import Undo
from fake_provider import KEY, Provider


def test_command_undo_reverts_created_and_modified_files(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    existing = work / "notes.txt"
    existing.write_text("before", encoding="utf-8")
    undo = Undo(tmp_path / "undo")
    undo.begin("c1", "run script")
    turn_dir = tmp_path / "undo" / "c1"
    before = _dock_undo.snapshot_before(work, turn_dir)
    existing.write_text("after", encoding="utf-8")
    created = work / "out.txt"
    created.write_text("new", encoding="utf-8")
    _dock_undo.record_after(work, turn_dir, before)
    done, left = undo.back("c1", undo.last("c1"))
    assert str(existing) in done and str(created) in done and not left
    assert existing.read_text(encoding="utf-8") == "before"
    assert not created.exists()
    undo.close()


def test_command_undo_restores_deleted_files_and_skips_ignored_dirs(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    removed = work / "sub" / "gone.txt"
    removed.parent.mkdir()
    removed.write_text("keep me", encoding="utf-8")
    for skip in (".git", "node_modules", ".venv", "__pycache__"):
        (work / skip).mkdir()
        (work / skip / "ignored.txt").write_text("v0", encoding="utf-8")

    undo = Undo(tmp_path / "undo")
    undo.begin("c1", "delete and build")
    turn_dir = tmp_path / "undo" / "c1"
    before = _dock_undo.snapshot_before(work, turn_dir)
    removed.unlink()
    for skip in (".git", "node_modules", ".venv", "__pycache__"):
        (work / skip / "ignored.txt").write_text("v1", encoding="utf-8")
        (work / skip / "extra.txt").write_text("new", encoding="utf-8")

    entries = _dock_undo.record_after(work, turn_dir, before)
    assert [e["path"] for e in entries] == [str(removed)]
    done, left = undo.back("c1", undo.last("c1"))
    assert done == [str(removed)] and left == []
    assert removed.read_text(encoding="utf-8") == "keep me"
    for skip in (".git", "node_modules", ".venv", "__pycache__"):
        assert (work / skip / "ignored.txt").read_text(encoding="utf-8") == "v1"
    undo.close()


def test_command_undo_marks_oversized_files_lost(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    big = work / "blob.bin"
    big.write_bytes(b"x" * 1024)
    turn_dir = tmp_path / "turn"
    turn_dir.mkdir()
    before = _dock_undo.snapshot_before(work, turn_dir, max_total=512, max_file=256)
    big.write_bytes(b"y" * 1024)
    entries = _dock_undo.record_after(work, turn_dir, before)
    assert any(e["path"] == str(big) and e["lost"] is True for e in entries)


def test_command_undo_enforces_total_cap_and_new_oversized_artifact(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    first = work / "a.bin"
    second = work / "b.bin"
    first.write_bytes(b"a" * 300)
    second.write_bytes(b"b" * 300)
    untouched = work / "untouched_big.bin"
    untouched.write_bytes(b"u" * 600)

    undo = Undo(tmp_path / "undo")
    undo.begin("c1", "build")
    turn_dir = tmp_path / "undo" / "c1"
    before = _dock_undo.snapshot_before(work, turn_dir, max_total=400, max_file=400)
    first.write_bytes(b"A" * 300)
    second.write_bytes(b"B" * 300)
    created_big = work / "artifact.bin"
    created_big.write_bytes(b"z" * 600)

    entries = _dock_undo.record_after(work, turn_dir, before)
    by_path = {e["path"]: e for e in entries}
    assert str(untouched) not in by_path  # untouched oversized file must not pollute turn
    assert by_path[str(first)]["lost"] is False
    assert by_path[str(second)]["lost"] is True  # exceeded max_total
    assert by_path[str(created_big)]["lost"] is True  # exceeded max_file

    done, left = undo.back("c1", undo.last("c1"))
    assert done == [str(first)]
    assert set(left) == {str(second), str(created_big)}
    assert first.read_bytes() == b"a" * 300
    assert second.read_bytes() == b"B" * 300
    undo.close()


def test_command_undo_wraps_execute_when_pointer_set(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    target = work / "data.txt"
    target.write_text("v1", encoding="utf-8")
    undo = Undo(tmp_path / "undo")
    undo.begin("c1", "run command")

    class FakeFS:
        def write(self, file_path, content):
            return types.SimpleNamespace(error=None)

        def edit(self, file_path, old_string, new_string):
            return types.SimpleNamespace(error=None)

        def delete(self, file_path):
            return types.SimpleNamespace(error=None)

    class FakeShell(FakeFS):
        def __init__(self, cwd: Path):
            self.cwd = cwd

        def _execute(self, command: str, *, timeout=None, cancellation_event=None):
            target.write_text("v2", encoding="utf-8")
            (self.cwd / "made.txt").write_text("created", encoding="utf-8")
            return types.SimpleNamespace(output="ok", exit_code=0, truncated=False)

        def execute(self, command: str, *, timeout=None):
            return self._execute(command, timeout=timeout)

    fake_deepagents = types.ModuleType("deepagents")
    fake_backends = types.ModuleType("deepagents.backends")
    fake_fs_mod = types.ModuleType("deepagents.backends.filesystem")
    fake_ls_mod = types.ModuleType("deepagents.backends.local_shell")
    fake_fs_mod.FilesystemBackend = FakeFS
    fake_ls_mod.LocalShellBackend = FakeShell
    monkeypatch.setitem(sys.modules, "deepagents", fake_deepagents)
    monkeypatch.setitem(sys.modules, "deepagents.backends", fake_backends)
    monkeypatch.setitem(sys.modules, "deepagents.backends.filesystem", fake_fs_mod)
    monkeypatch.setitem(sys.modules, "deepagents.backends.local_shell", fake_ls_mod)

    monkeypatch.setenv("DOCK_UNDO_POINTER", str(undo.pointer))
    monkeypatch.setenv("DOCK_FOLDER", str(work))
    monkeypatch.delenv("DOCK_UNDO", raising=False)
    _dock_undo.start()

    shell = FakeShell(work)
    shell.execute("echo hi")
    assert target.read_text(encoding="utf-8") == "v2"
    assert (work / "made.txt").exists()

    done, left = undo.back("c1", undo.last("c1"))
    assert set(done) == {str(target), str(work / "made.txt")} and not left
    assert target.read_text(encoding="utf-8") == "v1"
    assert not (work / "made.txt").exists()
    undo.close()


def test_session_execute_command_is_undone_end_to_end(tmp_path, monkeypatch):
    provider = Provider()
    form = {"name": "Reviewer", "description": "", "provider": "compatible", "model": "small", "key": "MODEL_KEY", "prompt": "You help.", "tools": ["calculator"], "address": provider.url}
    for name, text in kinds.files_for("harness", "helper", form).items():
        (tmp_path / "agents/helper" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "agents/helper" / name).write_text(text, encoding="utf-8")
    (tmp_path / "agents/helper/harness.yaml").write_text("may: {commands: ask}\n", encoding="utf-8")
    monkeypatch.setenv("DOCK_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MODEL_KEY", KEY)
    keys.__init__()

    project = tmp_path / "project"
    project.mkdir()
    (project / "notes.txt").write_text("before", encoding="utf-8")
    (tmp_path / "state").mkdir(exist_ok=True)

    async def play() -> None:
        async def yes(*_) -> bool:
            return True

        session = terminal.Session(tmp_path / "agents", "helper", project, tmp_path / "state", yes, yes)
        try:
            async def say(text: str) -> dict:
                msg = text
                while msg is not None:
                    last = [event async for event in session.say(msg)][-1]
                    msg = "yes" if last["type"] == "interrupt" else None
                return last

            cmd = 'python3 -c "from pathlib import Path; Path(\'notes.txt\').write_text(\'after\'); Path(\'created.txt\').write_text(\'new\')"'
            end = await say(f'use execute {json.dumps({"command": cmd})}')
            assert end["type"] == "done"
            assert (project / "notes.txt").read_text(encoding="utf-8") == "after"
            assert (project / "created.txt").read_text(encoding="utf-8") == "new"

            done, left = session.put_back(session.last_changes())
            assert set(done) == {"notes.txt", "created.txt"} and not left
            assert (project / "notes.txt").read_text(encoding="utf-8") == "before"
            assert not (project / "created.txt").exists()
        finally:
            await session.close()

    try:
        asyncio.run(play())
    finally:
        provider.close()
