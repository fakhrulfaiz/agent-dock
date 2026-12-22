"""What the starters in `dock.kinds` share: writing the files of a new agent from what a person filled in.

They are ordinary files to go on editing. Text from the form only ever becomes a string: see `literal`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

from dock.config import allowed_variable
from dock.files import FileProblem, encode

HERE = Path(__file__).parent / "starters"
TOOLS = ("current_time", "calculator", "fetch_page")
MODEL_NAME = re.compile(r"[\w.:/@+-]{1,200}")
MAX_TEXT = 100_000
MAX_ITEMS = 20

TIME_ZONES = "tzdata==2026.6; sys_platform == 'win32'"  # Linux has its own, Windows none
PROVIDERS = {
    "deepseek": {"package": "langchain-deepseek==1.2.1", "class": "ChatDeepSeek", "module": "langchain_deepseek", "crew": "deepseek"},
    "openai": {"package": "langchain-openai==1.8.11", "class": "ChatOpenAI", "module": "langchain_openai", "crew": "openai"},
}
PROVIDERS["compatible"] = PROVIDERS["openai"]  # the same protocol at another address


def literal(text: str) -> str:
    """Python source that is exactly this text, over several lines when the text has them."""
    body = text.replace("\\", "\\\\").replace('"', '\\"')
    if "\n" in text:
        # Quotes are only a problem three in a row or at the end.
        body = re.sub(r'"""+', lambda m: '\\"' * len(m[0]), text.replace("\\", "\\\\"))
        if body.endswith('"'):
            body = body[:-1] + '\\"'
        source = f'"""\\\n{body}"""'
    else:
        source = f'"{body}"'
    try:
        if text.replace("\n", "").replace("\t", "").isprintable() and ast.literal_eval(source) == text:
            return source
    except (SyntaxError, ValueError):
        pass
    return ascii(text)


def text_field(data: dict, name: str, label: str, required: bool = True, one_line: bool = False) -> str:
    value = data.get(name, "")
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise FileProblem(f"{label} must be text")
    value = value.replace("\r\n", "\n").strip()
    encode(value)
    if required and not value:
        raise FileProblem(f"{label} is empty")
    return " ".join(value.split()) if one_line else value


def list_field(data: dict, name: str, label: str) -> list[dict]:
    value = data.get(name)
    if not isinstance(value, list) or not value or not all(isinstance(v, dict) for v in value):
        raise FileProblem(f"Add at least one {label}")
    if len(value) > MAX_ITEMS:
        raise FileProblem(f"More than {MAX_ITEMS} is too many")
    return value


def tools_field(data: dict) -> list[str]:
    value = data.get("tools") or []
    if not isinstance(value, list) or any(v not in TOOLS for v in value):
        raise FileProblem("There is no such tool")
    return [name for name in TOOLS if name in value]


class Model:
    """The model part of the form."""

    def __init__(self, data: dict) -> None:
        self.provider = data.get("provider") or "deepseek"
        if self.provider not in PROVIDERS:
            raise FileProblem("There is no such provider")
        self.name = text_field(data, "model", "Model", one_line=True)
        if not MODEL_NAME.fullmatch(self.name):
            raise FileProblem("The model name has characters that are not allowed")
        self.key = text_field(data, "key", "Key variable", required=self.provider != "compatible", one_line=True)
        if self.key and not allowed_variable(self.key):
            raise FileProblem("The key variable is a name such as DEEPSEEK_API_KEY, not the key itself")
        self.address = text_field(data, "address", "Address", self.provider == "compatible", True)
        if self.address and not re.fullmatch(r"https?://[^\s]+", self.address):
            raise FileProblem("The address must start with http:// or https://")

    def arguments(self) -> str:
        key = f'os.environ["{self.key}"]' if self.key else '"none"'
        address = f", base_url={literal(self.address)}" if self.provider == "compatible" else ""
        return f"api_key={key}{address}"

    @property
    def about(self) -> dict:
        return PROVIDERS[self.provider]


def settings(**values) -> str:
    """agent.yaml, with the empty settings left out."""
    return "".join(setting(name, value) for name, value in values.items() if value)


def setting(name: str, value: str | list) -> str:
    """One line of agent.yaml."""
    dumped = yaml.safe_dump([value], allow_unicode=True, width=10_000_000, default_flow_style=True)
    return f"{name}: {dumped.strip()[1:-1]}\n"


def project(agent_id: str, packages: list[str]) -> str:
    listed = "\n" + "".join(f'  "{p}",\n' for p in packages) if packages else ""
    return (
        f'[project]\nname = "{agent_id}"\nversion = "0.1.0"\nrequires-python = ">=3.12,<3.13"\n'
        f"dependencies = [{listed}]\n\n[tool.uv]\npackage = false\n"
    )


def about(data: dict, **more) -> str:
    """agent.yaml with the name and description from the form."""
    return settings(
        name=text_field(data, "name", "Name", one_line=True),
        description=text_field(data, "description", "Description", False, True), **more,
    )


def example(file: str) -> str:
    return (HERE / file).read_text(encoding="utf-8")


def tools_file(names: list[str], decorator: str) -> str:
    """tools.py with the chosen starters; the parts are in starters/tools.py. `decorator` imports `tool`."""
    source = (HERE / "tools.py").read_text(encoding="utf-8")
    parts = dict(re.findall(r"^# --- (\w+)\n(.*?)(?=^# --- |\Z)", source, re.DOTALL | re.MULTILINE))
    imports = {line for name in names for line in parts[f"{name}_imports"].strip().splitlines()}
    plain = sorted(line for line in imports if line.startswith("import "))
    named = sorted(line for line in imports if line.startswith("from "))
    head = "\n".join([*plain, *named]) + "\n\n" + decorator + "\n"
    return head + "".join("\n\n" + parts[name].strip() + "\n" for name in names)
