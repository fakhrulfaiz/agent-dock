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

SECRET = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASS", "PWD", "CREDENTIAL", "AUTH", "DSN", "URL", "URI", "CONNECTION", "PRIVATE", "SALT", "COOKIE", "WEBHOOK", "CERT", "BEARER", "SIGNATURE")
PLAIN = ("HOST", "PORT", "_DB", "DATABASE", "NAME", "USER", "USERNAME", "REGION", "MODEL", "_LLM", "LEVEL", "DEBUG", "SIZE", "_NUM")


def is_secret(name: str) -> bool:
    """Its value never goes to the page or into a file."""
    upper = name.upper()
    return any(word in upper for word in SECRET) and upper != "BASE_URL" and not upper.endswith(("_BASE_URL", "_TOKENS"))


def plain_address(name: str, value: object) -> bool:
    """An address of a site or a service with nothing in it that lets somebody in: no sign-in, no question, and no long part that could be a key."""
    upper = name.upper()
    if not upper.endswith(("URL", "URI")) or is_secret(upper[:-3]):
        return False
    return bool(re.fullmatch(r"https?://[A-Za-z0-9.-]{1,100}(?::[0-9]{1,5})?(?:/[A-Za-z0-9._-]{1,20}){0,4}/?", str(value)))


def may_be_secret(name: str) -> bool:
    """For what is hidden in logs and replies: when in doubt it is one."""
    return is_secret(name) or not name.upper().endswith(PLAIN)


PUBLIC = ("NEXT_PUBLIC_", "VITE_", "REACT_APP_", "PUBLIC_", "NUXT_PUBLIC_", "GATSBY_")  # what begins so is written into pages that everybody can read
TITLES = {"SUPABASE": "Supabase", "NEO4J": "Neo4j", "REDIS": "Redis", "GITHUB": "GitHub", "LANGSMITH": "LangSmith", "LANGCHAIN": "LangSmith", "LANGFUSE": "Langfuse", "AWS": "AWS", "AZURE": "Azure",
          "STRIPE": "Stripe", "SLACK": "Slack", "TWILIO": "Twilio", "TAVILY": "Search", "SERPER": "Search", "SERPAPI": "Search", "EXA": "Search", "BRAVE": "Search", "FIRECRAWL": "Search", "NEWS": "Search",
          "POSTGRES": "Database", "POSTGRESQL": "Database", "PG": "Database", "DB": "Database", "DATABASE": "Database", "MYSQL": "Database", "MONGO": "Database", "MONGODB": "Database", "SQLITE": "Database",
          "QDRANT": "Database", "CHROMA": "Database", "PINECONE": "Database", "WEAVIATE": "Database", "MILVUS": "Database", "SMTP": "Mail", "EMAIL": "Mail", "MAIL": "Mail", "SENDGRID": "Mail", "RESEND": "Mail",
          **dict.fromkeys(("OPENAI", "ANTHROPIC", "DEEPSEEK", "GROQ", "GEMINI", "MISTRAL", "COHERE", "OPENROUTER", "OLLAMA", "TOGETHER", "XAI", "HF", "HUGGINGFACE", "HUGGINGFACEHUB", "LLM", "MODEL", "EMBEDDING"), "Models")}


def plain_name(name: str) -> str:
    """Without what a web framework puts before it."""
    return next((name[len(one):] for one in PUBLIC if name.startswith(one)), name)


def group_of(name: str) -> str:
    """The service it belongs to, by its name. A person sees them together."""
    name = plain_name(name.upper())
    first = name.split("_")[0]
    return "Models" if name.startswith(("GOOGLE_API_KEY", "GOOGLE_GENERATIVE")) else TITLES.get(first) or ("Google" if first in ("GOOGLE", "GCP") else "Other")


def stand_in(name: str) -> str:
    """For looking into an agent before the value is there. Code that reads a number at import needs one."""
    upper = name.upper()
    if upper.endswith(("PORT", "TIMEOUT", "SIZE", "_NUM")):
        return "1"
    return "http://127.0.0.1:1" if upper.endswith(("URL", "URI", "ENDPOINT")) else "not-set"


def read_values(given: object) -> dict[str, str]:
    """`values` of agent.yaml: plain ones only, as the file is shown, copied and published."""
    if given is None:
        return {}
    if not isinstance(given, dict) or not all(isinstance(v, str | int | float) for v in given.values()):
        raise ValueError("values in agent.yaml must be names with a text or a number each")
    for name in given:
        if not isinstance(name, str) or not allowed_variable(name):
            raise ValueError(f"'{name}' cannot be listed in values")
        if is_secret(name) and not plain_address(name, given[name]):
            raise ValueError(f"{name} looks like a secret, so it cannot be in values. List it in env, and give its value under Settings")
    return {name: str(value).lower() if isinstance(value, bool) else str(value) for name, value in given.items()}


def defaults_in(code: str) -> dict[str, str | None]:
    """What Python code reads: with the value it takes when nothing is given ("" when that is worked out there), or None when it needs one."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return {}
    fixed = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) for t in n.targets if isinstance(t, ast.Name)}
    instead: dict[ast.AST, ast.expr] = {}  # `read or other`
    for node in ast.walk(tree):
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            instead |= dict(zip(node.values, node.values[1:]))
    found: dict[str, str | None] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and ast.unparse(node.value).endswith("environ"):
            name, default = node.slice, None
        elif isinstance(node, ast.Call) and node.args and ast.unparse(node.func).endswith(("environ.get", "getenv")):
            name, default = node.args[0], node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "default"), instead.get(node))
        else:
            continue
        if not isinstance(name, ast.Constant) or not isinstance(name.value, str):
            continue
        value = default.value if isinstance(default, ast.Constant) else fixed.get(default.id, "") if isinstance(default, ast.Name) else "" if default is not None else None
        nothing = value is None or isinstance(default, ast.Constant) and value == ""
        now = None if nothing else str(value)
        found[name.value] = now if name.value not in found or found[name.value] is not None and now is None else found[name.value]
    return found


KNOWN: dict[Path, tuple[str, dict[str, str]]] = {}


def defaults(directory: Path, version: str) -> dict[str, str]:
    """The plain variables that the code can do without, each with what it takes then. `version` changes when the code does."""
    if (known := KNOWN.get(directory)) and known[0] == version:
        return known[1]
    found: dict[str, str | None] = {}
    seen = 0
    for root, folders, names in os.walk(directory):
        folders[:] = sorted(f for f in folders if f[0] != "." and f not in SKIPPED and not made_by_tool(os.path.join(root, f)) and not leads_out(os.path.join(root, f)))
        for name in sorted(names):
            path = os.path.join(root, name)
            if not name.endswith(".py") or leads_out(path) or (seen := seen + 1) > MOST_FILES:
                continue
            try:
                with open(path, "rb") as opened:
                    text = opened.read(MOST_BYTES).decode("utf-8", "replace")
            except OSError:
                continue
            if "environ" in text or "getenv" in text:
                for one, value in defaults_in(text).items():
                    found[one] = None if value is None or found.get(one, "") is None else found.get(one) or value
    plain = {name: value for name, value in found.items() if value is not None and not is_secret(name)}
    KNOWN[directory] = (version, plain)
    return plain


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
