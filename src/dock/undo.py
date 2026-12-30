"""Takes back what a harness changed in the folder of a person, one message at a time. The copies are made in its process, by _dock_undo."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from dock import system

DAYS = 30  # that copies are kept


@dataclass
class Turn:
    """What one message changed, by path: the copy of before (None: the file was not there) and what the file was afterwards."""

    at: int  # its line
    files: dict[str, dict] = field(default_factory=dict)


class Undo:
    def __init__(self, place: Path) -> None:
        self.place = place
        place.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.pointer = place / f"{uuid.uuid4().hex}.now"
        for one in place.iterdir():
            if one.stat().st_mtime < time.time() - DAYS * 86400:
                shutil.rmtree(one, ignore_errors=True) if one.is_dir() else one.unlink(missing_ok=True)

    def _lines(self, chat: str) -> list[dict]:
        try:
            return [json.loads(line) for line in (self.place / chat / "changes.jsonl").read_text(encoding="utf-8").splitlines()]
        except FileNotFoundError:
            return []

    def begin(self, chat: str) -> None:
        """A new message in this chat."""
        folder = self.place / chat
        folder.mkdir(exist_ok=True, mode=0o700)
        with (folder / "changes.jsonl").open("a", encoding="utf-8", newline="\n") as out:
            out.write('{"turn": true}\n')
        self.pointer.write_text(str(folder), encoding="utf-8")

    def last(self, chat: str) -> Turn | None:
        """The latest message that changed files."""
        found = None
        for at, line in enumerate(self._lines(chat)):
            if "turn" in line:
                turn = Turn(at)
            else:
                known = turn.files.setdefault(line["path"], line)
                known["after"], known["lost"] = line["after"], known.get("lost", False)
                found = turn
        return found

    def back(self, chat: str, turn: Turn) -> tuple[list[str], list[str]]:
        """Puts its files back. Returns those, and those that stay because they were changed again since, or could not be kept."""
        done, left = [], []
        for path, one in turn.files.items():
            file = Path(path)
            now = None if not file.exists() else hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() and not file.is_symlink() else ""
            if one["lost"] or now != one["after"]:
                left.append(path)
                continue
            try:
                if one["copy"] is None:
                    file.unlink(missing_ok=True)
                else:
                    file.parent.mkdir(parents=True, exist_ok=True)
                    partial = file.with_name(f".{file.name}.{uuid.uuid4().hex[:8]}")
                    shutil.copy2(self.place / chat / one["copy"], partial)
                    system.retry(os.replace, partial, file)
                done.append(path)
            except OSError:
                left.append(path)
        kept = self._lines(chat)[:turn.at]
        (self.place / chat / "changes.jsonl").write_text("".join(json.dumps(line) + "\n" for line in kept), encoding="utf-8", newline="\n")
        return done, left

    def close(self) -> None:
        self.pointer.unlink(missing_ok=True)
