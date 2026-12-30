"""Starts a coding agent without what a person added to it: skills, plugins, connected tools and instructions.

Asking for a small change to an agent needs none of it, and the model would read all of it at every step. The sign-in, the model
and the providers stay those of the person. Their settings are only read, and nothing of them is written.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("dock")


@dataclass(frozen=True)
class Trimmed:
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    meta: dict | None = None  # `_meta` of a session


def text_of(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, ValueError):
        return ""


def with_comments(text: str) -> dict:
    """JSON as OpenCode takes it, with comments and commas at the end."""
    strings = r'"(?:[^"\\]|\\.)*"'
    text = re.sub(rf"({strings})|//[^\n]*|/\*.*?\*/", lambda m: m[1] or " ", text, flags=re.S)
    text = re.sub(rf"({strings})|,(?=\s*[}}\]])", lambda m: m[1] or "", text, flags=re.S)
    found = json.loads(text)
    return found if isinstance(found, dict) else {}


CLAUDE_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep", "Bash", "WebFetch", "WebSearch", "TodoWrite", "Agent", "AskUserQuestion", "ExitPlanMode"]


def claude(home: Path, spare: Path) -> Trimmed:
    options = {"settingSources": [], "strictMcpConfig": True, "tools": CLAUDE_TOOLS}
    try:
        model = json.loads(text_of(home / "settings.json") or "{}").get("model")
    except (ValueError, AttributeError):
        model = None
    if isinstance(model, str) and model:  # without its settings it would take another, which may cost more
        options["model"] = model
    return Trimmed(env={"ENABLE_CLAUDEAI_MCP_SERVERS": "false"}, meta={"claudeCode": {"options": options}})


CODEX_OFF = ("apps", "plugins", "hooks", "multi_agent", "image_generation", "browser_use", "computer_use", "goals", "tool_suggest", "in_app_browser")


def codex(home: Path, spare: Path) -> Trimmed:
    config: dict = {"features": dict.fromkeys(CODEX_OFF, False), "project_doc_max_bytes": 0, "skills": {"include_instructions": False}}
    try:
        servers = tomllib.loads(text_of(home / "config.toml")).get("mcp_servers")
    except ValueError:
        servers = None
    if isinstance(servers, dict) and servers:
        config["mcp_servers"] = {name: {"enabled": False} for name in servers}
    return Trimmed(env={"CODEX_CONFIG": json.dumps(config)})


CONTENT = "OPENCODE_CONFIG_CONTENT"  # a part of its settings; ours are the permissions
OPENCODE_KEPT = ("model", "small_model", "provider", "providers", "enabled_providers", "disabled_providers")


def opencode(home: Path, spare: Path) -> Trimmed:
    own: dict = {}
    for name in ("config.json", "opencode.json", "opencode.jsonc"):
        try:
            own |= with_comments(text_of(home / name) or "{}")
        except ValueError:
            log.warning("%s of OpenCode cannot be read, so it starts with everything", name)
            return Trimmed()
    spare.mkdir(parents=True, exist_ok=True, mode=0o700)
    kept = {key: own[key] for key in OPENCODE_KEPT if key in own}
    return Trimmed(env={"OPENCODE_CONFIG_DIR": str(spare), "OPENCODE_DISABLE_CLAUDE_CODE": "1"} | ({CONTENT: json.dumps(kept)} if kept else {}))


def gemini(home: Path, spare: Path) -> Trimmed:
    return Trimmed(args=("--extensions", "none", "--allowed-mcp-server-names", "agent-dock"))


def opencode_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"


def together(env: dict[str, str], more: dict[str, str]) -> dict[str, str]:
    """Both, with the settings of OpenCode as one. What is in `env` counts first."""
    both = more | env
    if CONTENT in env and CONTENT in more:
        both[CONTENT] = json.dumps(json.loads(more[CONTENT]) | json.loads(env[CONTENT]))
    return both
