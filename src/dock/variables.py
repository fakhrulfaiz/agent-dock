"""The environment variables of an agent: which it lists, which its code reads, and what is safe to show of them."""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

from dock.config import PASSED_ON, allowed_variable
from dock.files import leads_out, made_by_tool

SOURCES = (".py", ".js", ".mjs", ".cjs", ".ts", ".go")
EXAMPLES = (".env.example", ".env.sample", ".env.template", "env.example")
SKIPPED = {"node_modules", "__pycache__", "venv", "tests", "test", "test-files"}
MOST_FILES, MOST_BYTES, MOST_NAMES = 2000, 400_000, 40
READS = re.compile(r"""(?:os\.environ(?:\.get)?|\benviron(?:\.get)?|\bgetenv|\bos\.Getenv|\bos\.LookupEnv|\bconfig|\benv(?:\.str|\.int|\.bool)?)\s*[\[(]\s*['"]([A-Z][A-Z0-9_]{1,80})['"]"""
                   r"""|process\.env(?:\.([A-Z][A-Z0-9_]{1,80})|\[\s*['"]([A-Z][A-Z0-9_]{1,80})['"]\s*\])""")
LISTED = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", re.MULTILINE)
# Of the system or of a framework, which nobody has to fill in.
NEVER = {*(name.upper() for name in PASSED_ON), "DJANGO_SETTINGS_MODULE", "PYTHONPATH", "VIRTUAL_ENV", "PORT", "NODE_ENV", "CI"}

SECRET = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASS", "PWD", "CREDENTIAL", "AUTH", "DSN", "URL", "URI", "CONNECTION", "PRIVATE", "SALT", "COOKIE", "WEBHOOK")
PLAIN = ("HOST", "PORT", "_DB", "DATABASE", "NAME", "USER", "USERNAME", "REGION", "MODEL", "_LLM", "LEVEL", "DEBUG", "SIZE", "_NUM")


def is_secret(name: str) -> bool:
    """Its value never goes to the page. When in doubt it is one."""
    upper = name.upper()
    return any(word in upper for word in SECRET) or not upper.endswith(PLAIN)


def stand_in(name: str) -> str:
    """For looking into an agent before the value is there. Code that reads a number at import needs one."""
    upper = name.upper()
    if upper.endswith(("PORT", "TIMEOUT", "SIZE", "_NUM")):
        return "1"
    return "http://127.0.0.1:1" if upper.endswith(("URL", "URI", "ENDPOINT")) else "not-set"


def settings_of(code: str) -> list[str]:
    """The fields of classes of pydantic-settings, which read variables of the same name."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or not any(getattr(b, "id", getattr(b, "attr", "")) == "BaseSettings" for b in node.bases):
            continue
        prefix = re.search(r"env_prefix\s*=\s*['\"]([A-Za-z0-9_]*)['\"]", ast.get_source_segment(code, node) or "")
        found += [f"{prefix[1] if prefix else ''}{item.target.id}".upper() for item in node.body
                  if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and item.target.id != "model_config"]
    return found


def read_by_code(directory: Path) -> list[str]:
    """The names that the code of an agent reads, or its example of a .env file has. Only names: no value is looked at."""
    found: dict[str, None] = {}
    seen = 0
    for root, folders, names in os.walk(directory):
        folders[:] = sorted(f for f in folders if f[0] != "." and f not in SKIPPED and not made_by_tool(os.path.join(root, f)) and not leads_out(os.path.join(root, f)))
        for name in sorted(names):
            path = os.path.join(root, name)
            if not (name.endswith(SOURCES) or name in EXAMPLES) or leads_out(path) or (seen := seen + 1) > MOST_FILES:
                continue
            try:
                with open(path, "rb") as opened:
                    text = opened.read(MOST_BYTES).decode("utf-8", "replace")
            except OSError:
                continue
            if name in EXAMPLES:
                found |= dict.fromkeys(LISTED.findall(text))
                continue
            found |= dict.fromkeys(next(filter(None, groups)) for groups in READS.findall(text))
            if name.endswith(".py") and "BaseSettings" in text:
                found |= dict.fromkeys(settings_of(text))
    return [name for name in found if allowed_variable(name) and name.upper() not in NEVER][:MOST_NAMES]
