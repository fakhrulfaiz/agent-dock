"""The code of an agent from a Jupyter notebook, without a model: the same notebook always gives the same files.

The notebook is somebody else's text. Nothing of it is run here, and a key that is written in it goes into none of the files.
"""

from __future__ import annotations

import ast
import json
import re
import shlex
import textwrap
import warnings
from dataclasses import dataclass, field

from dock import starters
from dock.config import allowed_variable
from dock.edit.source import Source, called, text_in
from dock.files import FileProblem, parts_of

LARGEST = 20 * 1024 * 1024  # of a notebook, with its outputs
MOST_CODE = 1024 * 1024
MOST_PACKAGES = 100

# Calls that run the agent or a model, start a server, or wait for a person. Importing the agent must do none of that.
RUNS = {
    "invoke", "ainvoke", "stream", "astream", "astream_events", "batch", "abatch", "kickoff", "kickoff_async", "run", "arun", "run_sync", "run_async",
    "run_stream", "run_streamed", "run_until_complete", "generate_content", "launch", "serve_forever",
    "get_state", "get_state_history", "update_state",  # what a run left behind, which is not there
}
SHOWS = {"print", "pprint", "display", "help", "pretty_print", "show", "Markdown"}
PICTURES = {"display", "draw_mermaid_png", "draw_png", "draw_mermaid", "draw_ascii", "get_ipython"}
KEEP_CODE = {"capture", "time"}  # `%%` cells whose lines are ordinary code

# Keys that can be told by how they start.
KEYS = re.compile(
    r"(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9_-]{16,}|tvly-[A-Za-z0-9-]{16,}|hf_[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_\w{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|lsv2_[a-z]{2}_[a-f0-9_]{20,}|(?:pk|sk)-lf-[a-f0-9-]{20,}|AKIA[0-9A-Z]{16}|pplx-[A-Za-z0-9]{20,}"
    r"|fc-[a-f0-9]{24,}|r8_\w{20,}|nvapi-[\w-]{20,}|[sr]k_(?:live|test)_\w{16,}|eyJ[\w-]{10,2000}\.[\w-]{10,2000}\.[\w-]{10,2000})"
)
PREFIXES = (("sk-ant-", "ANTHROPIC_API_KEY"), ("sk-", "OPENAI_API_KEY"), ("tvly-", "TAVILY_API_KEY"), ("hf_", "HF_TOKEN"), ("gsk_", "GROQ_API_KEY"),
            ("AIza", "GOOGLE_API_KEY"), ("lsv2_", "LANGSMITH_API_KEY"), ("gh", "GITHUB_TOKEN"))
SECRET_NAME = re.compile(r"(?i:(api|access|secret|private|auth)_?key|apikey|_token|_secret|(^|_)(token|secret|password|passwd))$|^[A-Z0-9_]*_KEY$")
# A key in a line that may not be Python: a comment, a command, or a cell that cannot be read.
WRITTEN = (
    re.compile(r"(?i)\b(\w{0,60}?(?:key|token|secret|password|passwd))[\"'\]]{0,3}[ \t]{0,8}[:=,][ \t]{0,8}[\"']([^\"'\s]{8,})[\"']"),
    re.compile(r"(?m)(?:%env|%set_env|\bexport)[ \t]+(\w{0,60}(?:KEY|TOKEN|SECRET|PASSWORD))(?:=|[ \t]+)[\"']?([^\"'\s$]{8,})"),
)
USUAL = {about["class"]: starters.FIRST_MODELS[name][1] for name, about in starters.PROVIDERS.items() if about and starters.FIRST_MODELS[name][1]} | {
    "ChatAnthropic": "ANTHROPIC_API_KEY", "Anthropic": "ANTHROPIC_API_KEY", "OpenAI": "OPENAI_API_KEY", "ChatGroq": "GROQ_API_KEY",
    "ChatGoogleGenerativeAI": "GOOGLE_API_KEY", "TavilyClient": "TAVILY_API_KEY",
}
GENERIC = {"", "KEY", "API_KEY", "APIKEY", "TOKEN", "API_TOKEN", "SECRET", "SECRET_KEY", "ACCESS_TOKEN", "PASSWORD"}
REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[\w.,-]+\])?((===?|>=|<=|~=|!=|>|<)[\w.*+!-]+(,(===?|>=|<=|~=|!=|>|<)[\w.*+!-]+)*)?")
NEVER = (SyntaxError, ValueError, RecursionError, MemoryError, FileProblem)  # what reading a strange cell can raise


@dataclass
class Converted:
    code: str = ""  # the cells as one Python file
    files: dict[str, str] = field(default_factory=dict)  # those of %%writefile
    packages: list[str] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)  # what the code reads from the settings of the agent
    plain: set[str] = field(default_factory=set)  # variables that the code gives a value itself
    held_key: bool = False  # a key was written in it


def convert(data: bytes, name: str) -> Converted:
    """`name` is what a problem calls the notebook."""
    if len(data) > LARGEST:
        raise FileProblem(f"{name} is larger than {LARGEST // 1024 // 1024} MB, too large to make an agent from")
    cells = cells_of(data, name)
    found = Converted()
    secrets = {value for _, source in cells for pattern in WRITTEN for name, value in pattern.findall(source) if SECRET_NAME.search(name) and is_key(value)}
    read = []  # (number of the cell, its code or None when it cannot be read, its text as comments, names that a command gave)
    for number, source in cells:
        source, magic = cell_magic(source, found)
        if source is None:
            read.append((number, "", magic, set()))
            continue
        code, dead = without_ipython(source, found, secrets)
        read.append((number, code, magic, dead))
    trees = [tree for _, code, _, _ in read if (tree := parsed(code)) is not None]
    if any((getattr(n, "module", None) or "").split(".")[0] == "IPython" for tree in trees for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)):
        found.packages.append("ipython")  # a notebook has it without saying; the code that shows pictures imports it
    setters(trees, found)
    names = env_names(trees)
    changed = []
    dead: set[str] = set()
    for number, code, magic, gone in read:
        try:
            code = without_keys(code, names, found, secrets, dead)
            tree = ast.parse(code)
        except NEVER:
            tree = None
        changed.append((number, code, tree, magic, gone))
    runners = runners_in([tree for _, _, tree, _, _ in changed if tree is not None])
    parts, future = [], []
    for number, code, tree, magic, gone in changed:
        dead |= gone
        if tree is not None:
            text, before = kept(code, tree, runners, dead, future, secrets), set(dead)
            if not compiles(text):
                text, dead = None, before
        else:
            text = None
        if text is None:
            text = commented(code)
        parts.append("\n".join(filter(None, [f"# Cell {number}", *magic, text.strip("\n")])))
    for path, text in list(found.files.items()):
        try:
            found.files[path] = with_os(without_keys(text, names, found, secrets, set()))
        except NEVER:
            pass
    head = f"# Made from a notebook, without its outputs and its text cells.\n"
    head += "".join(f"from __future__ import {one}\n" for one in dict.fromkeys(future))
    body = "\n\n".join(parts) + "\n"
    if re.search(r"\bos\.environ\b", body):
        head += "import os\n"
    found.held_key = found.held_key or bool(secrets) or bool(KEYS.search(body)) or any(KEYS.search(t) for t in found.files.values())
    found.code = scrubbed(f"{head}\n{body}", secrets)
    found.files = {path: scrubbed(text, secrets) for path, text in found.files.items()}
    found.packages = list(dict.fromkeys(found.packages))[:MOST_PACKAGES]
    found.variables = [v for v in dict.fromkeys(found.variables) if allowed_variable(v)]
    return found


def cells_of(data: bytes, name: str) -> list[tuple[int, str]]:
    """The code cells, with their numbers among all cells."""
    wrong = FileProblem(f"{name} is not a notebook that can be read")
    try:
        about = json.loads(data.decode("utf-8-sig"))
        if "cells" in about:
            cells = about["cells"]
        else:  # nbformat 3
            cells = [cell for sheet in about["worksheets"] for cell in sheet["cells"]]
        metadata = about.get("metadata") or {}
        language = (metadata.get("kernelspec") or {}).get("language") or (metadata.get("language_info") or {}).get("name") or ""
        code = []
        total = 0
        for number, cell in enumerate(cells, 1):
            if cell.get("cell_type") != "code":
                continue
            language = language or cell.get("language") or ""
            source = cell.get("source", cell.get("input", ""))
            source = source if isinstance(source, str) else "".join(source)
            source = source.encode("utf-8", "replace").decode().replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
            total += len(source)
            if total > MOST_CODE:
                raise FileProblem(f"{name} has too much code to make an agent from")
            if source.strip():
                code.append((number, source))
        if not isinstance(language, str):
            raise wrong
    except FileProblem:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise wrong from None
    if language and not language.lower().startswith(("python", "ipython")):
        raise FileProblem(f"{name} is not written in Python")
    if not code:
        raise FileProblem(f"{name} has no code")
    return code


def cell_magic(source: str, found: Converted) -> tuple[str | None, list[str]]:
    """What a `%%` line at the start makes of a cell: the code that is left, or None, and the comments that say so."""
    said = []
    while (source := source.lstrip("\n")).lstrip().startswith("%%"):
        first, _, rest = source.lstrip().partition("\n")
        words = first[2:].split()
        kind = words[0] if words else ""
        if kind in KEEP_CODE:
            source = rest
            continue
        if kind not in ("writefile", "file"):
            return None, [*said, f"# Left out: a %%{re.sub(r'[^A-Za-z0-9_]', '', kind)[:40]} cell"]
        flags = [w for w in words[1:] if w in ("-a", "--append")]
        path = " ".join(w for w in words[1:] if w not in flags).strip("\"'").removeprefix("./")
        try:
            parts_of(path)
            if not path.endswith(".py"):
                raise FileProblem("")
        except FileProblem:
            return None, [*said, "# Left out: %%writefile with a file that is not a Python file in this folder"]
        text = rest if rest.endswith("\n") else rest + "\n"
        found.files[path] = found.files.get(path, "") + text if flags else text
        return None, [*said, f"# %%writefile {path}: a file of its own"]
    return source, said


def scan(line: str, quote: str, depth: int) -> tuple[str, str, int]:
    """Follows one line of Python: the quote that stays open, the open brackets, and the line without its comment."""
    at = 0
    while at < len(line):
        one = line[at]
        if quote:
            if one == "\\":
                at += 1
            elif line.startswith(quote, at):
                at += len(quote) - 1
                quote = ""
        elif one == "#":
            return "", line[:at], depth
        elif one in "\"'":
            quote = one * 3 if line.startswith(one * 3, at) else one
            at += len(quote) - 1
        elif one in "([{":
            depth += 1
        elif one in ")]}":
            depth = max(0, depth - 1)
        at += 1
    if len(quote) == 1 and not line.endswith("\\"):
        quote = ""  # a mistake in the code; it must not hide what follows
    return quote, line, depth


def without_ipython(source: str, found: Converted, secrets: set[str]) -> tuple[str, set[str]]:
    """The cell without the lines that only IPython knows, and the names that such a line would have given."""
    lines = textwrap.dedent(source).split("\n")
    out, dead, quote, depth, continued, at = [], set(), "", 0, False, 0
    while at < len(lines):
        line = lines[at]
        bare = line.strip()
        start = not quote and not depth and not continued
        given = start and re.match(r"([A-Za-z_][\w ,]*?)\s*=\s*[!%](?!=)", bare)
        if start and (bare.startswith(("!", "%", "?")) or given or (bare.endswith("?") and scan(bare, "", 0)[1].rstrip().endswith("?"))):
            while bare.endswith("\\") and at + 1 < len(lines):
                at += 1
                bare = bare[:-1].rstrip() + " " + lines[at].strip()
            if given:
                dead |= set(re.findall(r"\w+", given[1]))
            command(bare[len(given[0]) - 1:] if given else bare, found)
            indent = line[:len(line) - len(line.lstrip())]
            said = f"# Left out: {bare[:100]}"
            if KEYS.search(bare) or any(s in bare for s in secrets) or re.search(r"(?i)key|token|secret|passw|authorization|bearer", bare):
                said = "# Left out: a command that names a key"
            out.append(f"{indent}pass  {said}" if indent else said)  # a block must not end up empty
        else:
            quote, code, depth = scan(line, quote, depth)
            continued = not quote and code.endswith("\\")
            out.append(line)
        at += 1
    return "\n".join(out), dead


def command(line: str, found: Converted) -> None:
    """What a `!` or `%` line says about packages and variables. It is never run."""
    if said := re.match(r"(?:%env|%set_env|!\s*export)\s+([A-Za-z_]\w*)", line):
        if SECRET_NAME.search(said[1]):
            found.variables.append(said[1])
        return
    said = re.match(r"[!%]\s*(?:sudo\s+)?(?:uv\s+)?(?:python[\d.]*\s+-m\s+)?(?:uv\s+)?pip[\d.]*\s+(?:-\S+\s+)*?install\s+(.*)", line)
    if not said:
        return
    try:
        words = shlex.split(said[1], comments=True)
    except ValueError:
        return
    skip = False
    for word in words:
        if skip:
            skip = False
            continue
        if word in ("|", "||", "&&", ";", "&") or re.match(r"[012&]?>", word):
            break
        if word.startswith("-"):
            skip = word in ("-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-i", "--index-url", "--extra-index-url", "-f", "--find-links", "-t", "--target")
            continue
        last = word.endswith(";")
        one = re.sub(r"\s+", "", word.rstrip(";"))
        if REQUIREMENT.fullmatch(one) and not one.lower().endswith((".whl", ".gz", ".zip", ".txt", ".py")):
            found.packages.append(one)
        if last:
            break


def parsed(code: str) -> ast.Module | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(code)
    except NEVER:
        return None


def compiles(code: str) -> bool:
    """Only compiled, never run."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(code, "agent.py", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT, dont_inherit=True)
        return True
    except NEVER:
        return False


def asks(node: ast.AST | None) -> bool:
    """It takes a value from the person: getpass, the secrets of Colab, or input."""
    return isinstance(node, ast.Call) and (called(node) in ("getpass", "input") or of_colab(node))


def of_colab(node: ast.Call) -> bool:
    return called(node) == "get" and ast.unparse(node.func).endswith("userdata.get") and bool(node.args)


def environ_key(node: ast.AST) -> ast.expr | None:
    return node.slice if isinstance(node, ast.Subscript) and ast.unparse(node.value) in ("os.environ", "environ") else None


def assigned(node: ast.AST) -> tuple[list[ast.expr], ast.expr | None]:
    if isinstance(node, ast.Assign):
        return node.targets, node.value
    return ([node.target], node.value) if isinstance(node, ast.AnnAssign) else ([], None)


def setters(trees: list[ast.Module], found: Converted) -> None:
    """`def _set_env(var): os.environ[var] = getpass()` and then `_set_env("X")`: X is a variable the agent needs."""
    takes: dict[str, int] = {}
    for node in (n for tree in trees for n in ast.walk(tree)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = [a.arg for a in node.args.args]
            for inner in ast.walk(node):
                targets, value = assigned(inner)
                for key in filter(None, map(environ_key, targets)):
                    if isinstance(key, ast.Name) and key.id in names and value is not None and any(map(asks, ast.walk(value))):
                        takes[node.name] = names.index(key.id)

    def wanted(node: ast.AST, name: str | None = None) -> list[ast.expr]:
        """What goes to a setter, or is a key of os.environ that is asked for."""
        if isinstance(node, ast.Call) and called(node) in takes:
            return node.args[takes[called(node)]:][:1]
        targets, value = assigned(node)
        return [k for k in map(environ_key, targets) if k is not None] if name and value is not None and any(map(asks, ast.walk(value))) else []

    for node in (n for tree in trees for n in ast.walk(tree)):
        found.variables += filter(None, map(text_in, wanted(node)))
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and isinstance(node.iter, (ast.List, ast.Tuple)):
            if any(isinstance(one, ast.Name) and one.id == node.target.id for inner in ast.walk(node) for one in wanted(inner, node.target.id)):
                found.variables += filter(None, map(text_in, node.iter.elts))


def env_names(trees: list[ast.Module]) -> dict[str, str]:
    """`os.environ["OPENAI_API_KEY"] = key`: what `key` is called outside."""
    names = {}
    for node in (n for tree in trees for n in ast.walk(tree)):
        targets, value = assigned(node)
        for key in filter(None, map(environ_key, targets)):
            if isinstance(value, ast.Name) and text_in(key):
                names[value.id] = text_in(key)
    return names


def is_key(value: str) -> bool:
    """A text that is given to something with the name of a secret, and can be one."""
    return bool(KEYS.search(value)) or (
        len(value) >= 8 and not any(c.isspace() for c in value) and not value.startswith(("<", "[", "{", "$", "/")) and "://" not in value
        and not re.fullmatch(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)+|[a-z_-]{1,15}", value)  # the name of a variable, or a word
    )


def name_for(context: str, callee: str, value: str = "") -> str:
    """The variable for a key: from what it is given to, the class that takes it, or how it starts."""
    upper = re.sub(r"\W", "_", context).upper().strip("_")
    if upper in GENERIC or not re.fullmatch(r"[A-Z]\w*(KEY|TOKEN|SECRET|PASSWORD)", upper, re.ASCII):
        if callee in USUAL:
            return USUAL[callee]
        if prefix := next((name for start, name in PREFIXES if value.startswith(start)), None):
            return prefix
        if short := re.sub(r"Client$|^Chat|\W", "", callee).upper():
            upper = f"{short}_{upper or 'API_KEY'}"
    return upper if re.fullmatch(r"[A-Z]\w*", upper, re.ASCII) and allowed_variable(upper) else "API_KEY"


def without_keys(code: str, names: dict[str, str], found: Converted, secrets: set[str], colab: set[str]) -> str:
    """The code reading the settings of the agent where it asked a person, asked Colab, or had a key written out."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        source = Source("the notebook", code)

    def read(name: str) -> str:
        found.variables.append(name)
        return f'os.environ["{name}"]'

    def prompted(call: ast.Call, context: str, callee: str) -> str:
        prompt = " ".join(n.value for a in call.args for n in ast.walk(a) if isinstance(n, ast.Constant) and isinstance(n.value, str))
        said = re.search(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", prompt)
        return read(said[0] if said else name_for(names.get(context, context), callee))

    def visit(node: ast.AST, context: str = "", callee: str = "") -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
            if any(m == "google.colab" or m.startswith("google.colab.") or m == "google" and "colab" in [a.name for a in node.names] for m in modules):
                colab.update((a.asname or a.name).split(".")[0] for a in node.names)
                source.replace(node, f"pass  # Left out: {' '.join(source.of(node).split())[:100]}")
            return
        targets, value = assigned(node)
        key = next(filter(None, map(environ_key, targets)), None)
        if key is not None and value is not None:
            name, written = text_in(key), text_in(value)
            secret = name is not None and written is not None and (bool(SECRET_NAME.search(name)) or bool(KEYS.search(written)))
            if asks(value) or secret:
                if secret and is_key(written):
                    secrets.add(written)
                    found.held_key = True
                if asks(value) and of_colab(value) and (other := text_in(value.args[0])) and name is None:
                    found.variables.append(other)
                if name:
                    found.variables.append(name)
                said = name if name and allowed_variable(name) else "the key"
                source.replace(node, f"pass  # {said} comes from the settings of the agent")
                return
            if name and written is not None:
                found.plain.add(name)
        if isinstance(node, ast.Call):
            if of_colab(node):
                if wanted := text_in(node.args[0]):
                    source.replace(node, read(wanted) if allowed_variable(wanted) and wanted.isidentifier() else 'os.environ[""]')
                else:
                    source.replace(node, f"os.environ[{source.of(node.args[0])}]")
                return
            if called(node) == "getpass":
                source.replace(node, prompted(node, context, callee))
                return
            if called(node) == "input" and SECRET_NAME.search(context):
                source.replace(node, prompted(node, context, callee))
                return
        if isinstance(node, ast.Constant):
            written = node.value
            if isinstance(written, str) and (KEYS.fullmatch(written) or written in secrets or SECRET_NAME.search(context) and is_key(written)):
                secrets.add(written)
                found.held_key = True
                source.replace(node, read(name_for(names.get(context, context), callee, written)))
            return
        if isinstance(node, ast.JoinedStr):
            return  # its parts cannot be replaced; a key in it is taken out of the text
        if targets and value is not None:
            target = targets[0]
            said = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else text_in(getattr(target, "slice", None)) or ""
            visit(value, said, callee)
        elif isinstance(node, ast.Call):
            visit(node.func)
            for one in node.args:
                visit(one, context, called(node))
            for one in node.keywords:
                visit(one.value, one.arg or "", called(node))
        elif isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                visit(v, (text_in(k) or "") if k is not None else "", callee)
        elif isinstance(node, ast.arguments):
            every = [*node.posonlyargs, *node.args]
            for arg, default in [*zip(every[len(every) - len(node.defaults):], node.defaults), *zip(node.kwonlyargs, node.kw_defaults)]:
                if default is not None:
                    visit(default, arg.arg, callee)
        else:
            for child in ast.iter_child_nodes(node):
                visit(child, context, callee)

    visit(source.tree)
    return source.done()


def inner(node: ast.AST):
    """The node and what is in it, without what only runs when it is called."""
    waiting = [node]
    while waiting:
        one = waiting.pop()
        yield one
        for child in ast.iter_child_nodes(one):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                waiting.append(child)


def runs(node: ast.AST, runners: set[str]) -> bool:
    """Running it now would ask a model, wait for a person or draw a picture."""
    for one in inner(node):
        if isinstance(one, (ast.Await, ast.AsyncFor, ast.AsyncWith)) or isinstance(one, ast.comprehension) and one.is_async:
            return True
        if isinstance(one, ast.Call):
            name = called(one)
            if name in PICTURES or name in ("input", "Image") and isinstance(one.func, ast.Name):
                return True
            if isinstance(one.func, ast.Name) and name in runners or isinstance(one.func, ast.Attribute) and name in RUNS:
                return True
            if name in ("create", "parse") and re.search(r"\b(completions|messages|responses)\.\w+$", ast.unparse(one.func)):
                return True
    return False


def runners_in(trees: list[ast.Module]) -> set[str]:
    """The functions of the notebook that run the agent when they are called."""
    functions = {n.name: n for tree in trees for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    found: set[str] = set()
    while more := {name for name, node in functions.items() if name not in found and any(runs(line, found) for line in node.body)}:
        found |= more
    return found


def base(node: ast.AST) -> str:
    """The name that `result["messages"][-1].content` or `result.show()` starts with."""
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call, ast.Starred)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else ""


def uses(node: ast.AST, names: set[str]) -> bool:
    return any(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in names for n in ast.walk(node))


def only_shows(node: ast.stmt) -> bool:
    """A block with nothing that the code after it could need."""
    lines = [*getattr(node, "body", []), *getattr(node, "orelse", []), *getattr(node, "finalbody", []),
             *(line for h in getattr(node, "handlers", []) for line in h.body), *(line for c in getattr(node, "cases", []) for line in c.body)]
    return all(
        isinstance(line, ast.Pass) or isinstance(line, ast.Expr) and called(line.value) in SHOWS
        or isinstance(line, (ast.For, ast.While, ast.If, ast.With, ast.Try)) and only_shows(line)
        for line in lines
    )


def is_left_out(node: ast.stmt, runners: set[str], dead: set[str]) -> bool:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom, ast.Pass)):
        return False
    if isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and ast.unparse(node.test.left) == "__name__":
        return False  # it does not run when the agent is imported
    if runs(node, runners):
        return True
    if isinstance(node, ast.Expr):
        value = node.value
        if isinstance(value, ast.Constant):
            return False
        return not isinstance(value, ast.Call) or called(value) in SHOWS or base(value.func) in dead
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        value = node.value
        return isinstance(value, (ast.Attribute, ast.Subscript, ast.Call, ast.Name)) and base(value) in dead
    if isinstance(node, (ast.For, ast.While, ast.If, ast.With, ast.Try, ast.Match)):
        return only_shows(node) or uses(node, dead - stored(node))  # a loop may use the name of an earlier one again
    return isinstance(node, (ast.Assert, ast.Raise, ast.Delete)) and (uses(node, dead) or isinstance(node, ast.Raise))


def stored(node: ast.AST) -> set[str]:
    """The names that a statement gives a value."""
    found = {n.id for n in inner(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        found = {node.name}
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        found = {(a.asname or a.name).split(".")[0] for a in node.names}
    return found


def kept(code: str, tree: ast.Module, runners: set[str], dead: set[str], future: list[str], secrets: set[str]) -> str:
    """The cell with one comment for each statement that would run the agent or only shows something."""
    lines = code.split("\n")
    groups: list[tuple[int, int, list[ast.stmt]]] = []  # statements that share lines
    for node in tree.body:
        first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))]) - 1
        if groups and first < groups[-1][1]:
            groups[-1] = (groups[-1][0], node.end_lineno, [*groups[-1][2], node])
        else:
            groups.append((first, node.end_lineno, [node]))
    out, done = [], 0
    for first, end, nodes in groups:
        out += lines[done:first]
        done = end
        new, whole = [], True
        for node in nodes:
            if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                future += [a.name for a in node.names]
                whole = False
            elif is_left_out(node, runners, dead):
                dead |= stored(node)
                whole = False
                said = (ast.get_source_segment(code, node) or "").split("\n")[0].strip()[:100]
                if said and not KEYS.search(said) and not any(s in said for s in secrets):
                    new.append(f"# Left out: {said}")
            else:
                dead -= stored(node)
                new.append(ast.get_source_segment(code, node) or "")
        out += lines[first:end] if whole else new
    return "\n".join(out + lines[done:])


def commented(code: str) -> str:
    return "\n".join(["# This cell could not be read as Python:", *(f"# {line}" for line in code.strip("\n").split("\n"))])


def with_os(code: str) -> str:
    """A file of %%writefile that now reads os.environ needs the import."""
    tree = parsed(code)
    if tree is None or "os.environ" not in code or any(isinstance(n, ast.Import) and any(a.name == "os" and not a.asname for a in n.names) for n in tree.body):
        return code
    later = next((n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module == "__future__" or isinstance(n, ast.Expr) and text_in(n.value) is not None)), None)
    lines = code.split("\n")
    at = min([later.lineno, *(d.lineno for d in getattr(later, "decorator_list", []))]) - 1 if later else 0
    lines.insert(at, "import os")
    return "\n".join(lines)


def scrubbed(text: str, secrets: set[str]) -> str:
    """The last guard: whatever is left of a key, also in a comment or in the middle of a text."""
    for one in sorted(secrets, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(one)}(?![A-Za-z0-9])", "...", text)  # not a part of a longer word
    return KEYS.sub("...", text)
