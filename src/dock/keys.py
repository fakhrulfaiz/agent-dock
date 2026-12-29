"""The keys of agents: those set on the page, else those agent-dock was started with. See docs/keys.md.

Saved ones are encrypted with a key made from DOCK_TOKEN, so the file alone is of no use. Their values never go to the page or the log.
A value can also be for one agent only, saved as `<agent id>/<name>`; no other agent gets it (dock.variables has what may be shown).
"""

from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from dock import system
from dock.config import PASSED_ON, allowed_variable
from dock.files import FileProblem

log = logging.getLogger("dock")

FILE = ".keys.json"  # with a dot, as the state of an agent begins with its id
MAX_VALUE = 20_000
SAME = "\0"  # a value that begins so is the name of another one, as no value of a person has this in it


def may_be(name: str) -> None:
    if not allowed_variable(name) or name.upper() in {n.upper() for n in PASSED_ON} or name.upper().startswith("LC_"):
        raise FileProblem(f"{name[:100]} cannot be set here")


class Keys:
    def __init__(self) -> None:
        self.saved: dict[str, str] = {}
        self.locked = False  # there are saved keys, made with another token
        self.path: Path | None = None
        self.salt, self.cipher = b"", None

    def open(self, state_dir: Path, token: str) -> None:
        self.__init__()
        self.path = state_dir / FILE
        try:
            about = json.loads(self.path.read_text(encoding="utf-8"))
            self.salt, sealed = base64.b64decode(about["salt"]), about["keys"].encode()
        except FileNotFoundError:
            self._begin(token)
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.exception("The saved keys could not be read")
            self.locked = True
            self._begin(token)
            return
        self.cipher = self._cipher(token, self.salt)
        try:
            self.saved = json.loads(self.cipher.decrypt(sealed))
        except (InvalidToken, ValueError):
            log.warning("The saved keys were made with another DOCK_TOKEN and cannot be read. Set them again on the page")
            self.locked = True
            self._begin(token)

    def _begin(self, token: str) -> None:
        self.salt = secrets.token_bytes(16)
        self.cipher = self._cipher(token, self.salt)

    @staticmethod
    def _cipher(token: str, salt: bytes) -> Fernet:
        return Fernet(base64.urlsafe_b64encode(Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(token.encode())))

    def value(self, name: str) -> str | None:
        """What an agent gets for a variable. Empty is the same as missing."""
        return self.saved.get(name) or os.environ.get(name) or None

    def origin(self, name: str) -> str | None:
        return "page" if self.saved.get(name) else "start" if os.environ.get(name) else None

    def own(self, agent_id: str, name: str) -> str | None:
        """The value for this agent only, or the one of another agent that it uses too."""
        found = self.saved.get(f"{agent_id}/{name}") or None
        if found is None or not found.startswith(SAME):
            return found
        there = found[len(SAME):]
        return (self.saved.get(there) if "/" in there else self.value(there)) or None

    def same_as(self, agent_id: str, name: str) -> tuple[str, str] | None:
        """The agent, empty for the shared ones, and the name of the value it uses, when that is not its own."""
        found = self.saved.get(f"{agent_id}/{name}", "")
        if not found.startswith(SAME):
            return None
        owner, _, theirs = found[len(SAME):].rpartition("/")
        return owner, theirs

    def users_of(self, name: str, agent_id: str = "") -> list[tuple[str, str]]:
        """Who uses this value as theirs: the agents, with their names for it."""
        there = SAME + (f"{agent_id}/{name}" if agent_id else name)
        return [(owner, theirs) for key, value in self.saved.items() if value == there for owner, _, theirs in [key.rpartition("/")]]

    def use(self, agent_id: str, name: str, owner: str, theirs: str) -> None:
        """From now on this agent gets the value of another one, also when that changes."""
        may_be(theirs)  # not what agent-dock itself was started with, such as its token
        if further := self.same_as(owner, theirs) if owner else None:
            owner, theirs = further
        if not (self.own(owner, theirs) if owner else self.value(theirs)):
            raise FileProblem("This key has no value", 404)
        if (owner, theirs) == (agent_id, name):
            raise FileProblem("That is this key itself")
        if users := self.users_of(name, agent_id):
            raise FileProblem(f"{', '.join(dict.fromkeys(one for one, _ in users))} uses this key, so it cannot follow another one", 409)
        self._write({**self.saved, f"{agent_id}/{name}": SAME + (f"{owner}/{theirs}" if owner else theirs)})

    def put(self, name: str, value, agent_id: str = "") -> None:
        """`agent_id`: for that agent only."""
        may_be(name)
        if not isinstance(value, str) or not value.strip() or "\0" in value or len(value) > MAX_VALUE:
            raise FileProblem("The key is empty" if isinstance(value, str) and not value.strip() else "This cannot be a key")
        self._write({**self.saved, f"{agent_id}/{name}" if agent_id else name: value.strip()})

    def hidden(self, agent_id: str, need: str) -> str | None:
        """The password that was made up for what an agent needs, see dock.needs. No variable has a name like this."""
        return self.saved.get(f"{agent_id}/needs:{need}")

    def hide(self, agent_id: str, need: str, value: str) -> None:
        self._write({**self.saved, f"{agent_id}/needs:{need}": value})

    def unhide(self, agent_id: str, need: str) -> None:
        self._write({key: value for key, value in self.saved.items() if key != f"{agent_id}/needs:{need}"})

    def forget(self, agent_id: str) -> None:
        """What was for this agent only, when it is deleted. The password of a database stays, as its data does."""
        left = {key: value for key, value in self.saved.items() if not key.startswith(f"{agent_id}/") or key.startswith(f"{agent_id}/needs:")}
        heirs: dict[str, str] = {}  # others that use one of its values keep it: the first gets it, the rest use that
        for key, value in list(left.items()):
            if value.startswith(f"{SAME}{agent_id}/"):
                left[key] = SAME + heirs[value] if value in heirs else self.saved.get(value[len(SAME):], "")
                heirs.setdefault(value, key)
        if left != self.saved:
            self._write(left)

    def remove(self, name: str, agent_id: str = "") -> None:
        name = f"{agent_id}/{name}" if agent_id else name
        if name not in self.saved:
            raise FileProblem("This key was not set on the page", 404)
        if agent_id and (users := [one for one, value in self.saved.items() if value == SAME + name]):
            raise FileProblem(f"{', '.join(dict.fromkeys(one.split('/')[0] for one in users))} uses it too. Give it another key first", 409)
        self._write({key: value for key, value in self.saved.items() if key != name and value != SAME + name})

    def _write(self, saved: dict[str, str]) -> None:
        partial = self.path.with_name(f"{FILE}.{secrets.token_hex(6)}")
        text = json.dumps({"salt": base64.b64encode(self.salt).decode(), "keys": self.cipher.encrypt(json.dumps(saved).encode()).decode()})
        try:
            if self.locked:  # perhaps the old token comes back
                system.retry(os.replace, self.path, self.path.with_name(f".keys-{time.strftime('%Y%m%d-%H%M%S')}.json"))
                self.locked = False
            with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as opened:
                opened.write(text)
                opened.flush()
                os.fsync(opened.fileno())
            system.retry(os.replace, partial, self.path)
        except OSError as error:
            partial.unlink(missing_ok=True)
            log.exception("The keys could not be saved")
            raise FileProblem("The key could not be saved; see the service log", 500) from error
        self.saved = saved


keys = Keys()  # one for the process, as the environment is
value = keys.value
