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


def _digest(file: Path) -> str:
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@dataclass
class Turn:
    """What one message changed, by path: the copy of before (None: the file was not there) and what the file was afterwards."""

    at: int  # its line
    files: dict[str, dict] = field(default_factory=dict)
    message: str = ""
    at_time: float = 0.0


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
            return [json.loads(line) for line in (self.place / chat / "changes.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        except FileNotFoundError:
            return []

    def begin(self, chat: str, message: str = "") -> None:
        """A new message in this chat."""
        folder = self.place / chat
        folder.mkdir(exist_ok=True, mode=0o700)
        entry = {"turn": True, "message": " ".join(message.split())[:120], "time": time.time()}
        with (folder / "changes.jsonl").open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.pointer.write_text(str(folder), encoding="utf-8")

    def turns(self, chat: str) -> list[Turn]:
        """All turns in this chat, oldest first."""
        found: list[Turn] = []
        current: Turn | None = None
        for at, line in enumerate(self._lines(chat)):
            if "turn" in line:
                current = Turn(at, message=str(line.get("message") or ""), at_time=float(line.get("time") or 0))
                found.append(current)
            elif current is not None:
                known = current.files.setdefault(line["path"], line)
                known["after"] = line["after"]
                known["lost"] = known.get("lost", False) or line.get("lost", False)
        return found

    def last(self, chat: str) -> Turn | None:
        """The latest message that changed files."""
        return next((turn for turn in reversed(self.turns(chat)) if turn.files), None)

    def back(self, chat: str, turn: Turn) -> tuple[list[str], list[str]]:
        """Puts its files back. Returns those, and those that stay because they were changed again since, or could not be kept."""
        done, left = [], []
        for path, one in turn.files.items():
            if one["lost"]:
                left.append(path)
                continue
            file = Path(path)
            now = None if not file.exists() and not file.is_symlink() else _digest(file) if file.is_file() and not file.is_symlink() else ""
            if now != one["after"]:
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

    def rewind(self, chat: str, index: int) -> tuple[list[str], list[str]]:
        """Restores every turn from the newest down to `index` (0-based into `turns(chat)`)."""
        all_turns = self.turns(chat)
        if index < 0 or index >= len(all_turns):
            return [], []
        done: list[str] = []
        left: list[str] = []
        for turn in reversed(all_turns[index:]):
            if turn.files:
                d, l = self.back(chat, turn)
                for p in d:
                    if p not in done:
                        done.append(p)
                for p in l:
                    if p not in left:
                        left.append(p)
        kept = self._lines(chat)[:all_turns[index].at]
        (self.place / chat / "changes.jsonl").write_text("".join(json.dumps(line) + "\n" for line in kept), encoding="utf-8", newline="\n")
        return done, left

    def close(self) -> None:
        self.pointer.unlink(missing_ok=True)
