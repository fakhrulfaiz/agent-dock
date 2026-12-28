"""Which pages and API addresses the web app of an agent has, read from its code. Nothing is run, so an address that the code puts together while it runs is not found."""

from __future__ import annotations

import ast
import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from dock.files import leads_out, made_by_tool

MOST_FILES, MOST = 400, 200
METHODS = {"get", "post", "put", "patch", "delete", "route", "api_route"}
PAGE = re.compile(r"\b(render|render_template|render_template_string|TemplateResponse|HTMLResponse|TemplateView|template_name|FileResponse|send_from_directory)\b")
DATA = re.compile(r"\b(JsonResponse|jsonify|api_view|APIView|\w*ViewSet|StreamingHttpResponse|JSONResponse|StreamingResponse|EventSourceResponse|redirect|HttpResponseRedirect|RedirectResponse)\b")
SCRIPT = re.compile(r"""\b(?:app|router|server|fastify|api)\.(get|post|put|patch|delete|all)\(\s*["'`](/[^"'`]*)["'`]""")
NEXT = re.compile(r"(?:^|/)app/(?:(.*)/)?(page|route)\.(?:tsx|jsx|ts|js)$")


@dataclass
class Module:
    path: str
    text: str
    tree: ast.Module
    names: dict[str, tuple[str, str]] = field(default_factory=dict)  # a name here: the module it comes from, and its name there


def of(directory: Path) -> dict:
    """`made_with`, and its pages and API, each with its place in the code."""
    modules, scripts, made = {}, [], ""
    for path in _files(directory):
        name = path.relative_to(directory).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:400_000]
            if path.suffix == ".py":
                module = Module(name, text, ast.parse(text))
                modules[name[:-3].replace("/", ".").removesuffix(".__init__")] = module
            else:
                scripts.append((name, text))
        except (OSError, SyntaxError, ValueError, RecursionError):
            continue
    found: list[dict] = []
    for name, module in modules.items():
        _imports(name, module)
    if (directory / "manage.py").is_file():
        made, found = "Django", _django(modules)
    if not found:
        made, found = _decorated(modules)
    if not found and scripts:
        made, found = _scripts(directory, scripts)
    if not found and (directory / "ui/index.html").is_file():
        made, found = "HTML", [{"path": "/", "page": True, "file": "ui/index.html", "line": 1}]
    seen, pages, api = set(), [], []
    for one in found:
        kind = pages if one.pop("page") else api
        if (one["path"], kind is pages) not in seen and len(kind) < MOST:
            seen.add((one["path"], kind is pages))
            kind.append(one)
    return {"made_with": made, "pages": pages, "api": api}


def _files(directory: Path) -> Iterator[Path]:
    seen = 0
    for root, folders, names in os.walk(directory):
        deep = len(Path(root).relative_to(directory).parts)
        folders[:] = sorted(f for f in folders if deep < 6 and f[0] != "." and f not in ("node_modules", "tests", "test", "venv", "migrations", "dist", "build")
                            and not leads_out(os.path.join(root, f)) and not made_by_tool(os.path.join(root, f)))
        for name in sorted(names):
            path = os.path.join(root, name)
            if name.endswith((".py", ".js", ".mjs", ".ts", ".tsx", ".jsx")) and not name.endswith(".d.ts") and not leads_out(path):
                if (seen := seen + 1) > MOST_FILES:
                    return
                yield Path(path)


def _imports(name: str, module: Module) -> None:
    package = name if module.path.endswith("__init__.py") else name.rpartition(".")[0]
    for node in ast.walk(module.tree):
        if isinstance(node, ast.ImportFrom):
            around = package.split(".") if package else []
            around = around[:len(around) - node.level + 1] if node.level else []
            source = ".".join([*around, *([node.module] if node.module else [])])
            for one in node.names:
                module.names[one.asname or one.name] = (source, one.name)
        elif isinstance(node, ast.Import):
            for one in node.names:
                module.names[one.asname or one.name] = (one.name, "")


def _text(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _called(node) -> str:
    """The last name of what is called: `views.home` and `home` are both home."""
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _keyword(call: ast.Call, name: str):
    return next((one.value for one in call.keywords if one.arg == name), None)


def _join(before: str, after: str) -> str:
    return "/" + re.sub(r"/{2,}", "/", f"{before}/{after}" if before else after).lstrip("/")


def _definition(modules: dict[str, Module], module: Module, node, deep: int = 0) -> str | None:
    """The code of a view, here or in the module it is imported from."""
    if isinstance(node, ast.Call):  # View.as_view(), or a decorator around a view
        node = node.func.value if isinstance(node.func, ast.Attribute) and node.func.attr == "as_view" else node.args[0] if node.args else node.func
    wanted, place = _called(node), module
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in module.names:
        source, inner = module.names[node.value.id]
        place = modules.get(f"{source}.{inner}".strip(".")) or modules.get(source)
    if place is None:
        return None
    for one in place.tree.body:
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and one.name == wanted:
            return "\n".join([ast.get_source_segment(place.text, one) or "", *(ast.unparse(d) for d in one.decorator_list)])
    if wanted in place.names and deep < 4:
        source, inner = place.names[wanted]
        if (there := modules.get(source)) is not None and inner:
            return _definition(modules, there, ast.Name(inner), deep + 1)
    return None


def _shows(code: str | None, path: str, otherwise: bool) -> bool:
    """Whether it is a page. One that shows a page and also answers with data is a page."""
    if code and PAGE.search(code):
        return True
    if code and DATA.search(code) or "api" in re.split(r"[/_-]", path):
        return False
    return otherwise


def _django(modules: dict[str, Module]) -> list[dict]:
    def read(module: Module, before: str, inside: tuple[str, ...]) -> Iterator[dict]:
        for node in module.tree.body:
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target if isinstance(node, ast.AugAssign | ast.AnnAssign) else None
            if _called(target) == "urlpatterns" and node.value is not None:
                yield from patterns(module, node.value, before, inside)

    def patterns(module: Module, node, before: str, inside: tuple[str, ...]) -> Iterator[dict]:
        for call in sorted((n for n in ast.walk(node) if isinstance(n, ast.Call) and _called(n.func) in ("path", "re_path", "url") and len(n.args) > 1), key=lambda n: (n.lineno, n.col_offset)):
            own = _text(call.args[0])
            if own is None:
                continue
            path = _join(before, own if _called(call.func) == "path" else re.sub(r"\(\?P<(\w+)>[^)]*\)", r"<\1>", own).strip("^$").replace("\\", ""))
            view = call.args[1]
            if isinstance(view, ast.Call) and _called(view.func) == "include" and view.args:
                given = view.args[0].elts[0] if isinstance(view.args[0], ast.Tuple) and view.args[0].elts else view.args[0]
                there = _text(given)
                if there and there in modules and there not in inside:
                    yield from read(modules[there], path, (*inside, there))
                elif not isinstance(given, ast.List):  # of a package, or a router; a list is walked anyway
                    yield {"path": path, "page": _shows(None, path, not (isinstance(given, ast.Attribute) and given.attr == "urls")), "file": module.path, "line": call.lineno}
                continue
            yield {"path": path, "page": _shows(_definition(modules, module, view), path, True), "file": module.path, "line": call.lineno}

    included = {text for module in modules.values() for node in ast.walk(module.tree)
                if isinstance(node, ast.Call) and _called(node.func) == "include" and node.args and (text := _text(node.args[0]))}
    return [one for name, module in modules.items() if name.rpartition(".")[2] == "urls" and name not in included for one in read(module, "", (name,))]


def _decorated(modules: dict[str, Module]) -> tuple[str, list[dict]]:
    """FastAPI and Flask: an address stands above its function, and a router or a blueprint may put something before it."""
    made, before = "", {}  # (module, name of the app or router): its prefix
    for name, module in modules.items():
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and isinstance(node.targets[0], ast.Name):
                kind = _called(node.value.func)
                if kind in ("FastAPI", "Flask", "Starlette", "APIRouter", "Blueprint"):
                    before[(name, node.targets[0].id)] = _text(_keyword(node.value, "prefix") or _keyword(node.value, "url_prefix")) or ""
                    made = kind if kind in ("FastAPI", "Flask") else made
    added = {}
    for name, module in modules.items():
        for node in ast.walk(module.tree):
            if not isinstance(node, ast.Call) or _called(node.func) not in ("include_router", "register_blueprint") or not node.args:
                continue
            given, where = node.args[0], (name, _called(node.args[0]))
            if isinstance(given, ast.Attribute) and isinstance(given.value, ast.Name) and given.value.id in module.names:
                source, inner = module.names[given.value.id]
                where = (f"{source}.{inner}".strip(".") if f"{source}.{inner}".strip(".") in modules else source, given.attr)
            elif isinstance(given, ast.Name) and given.id in module.names:
                where = module.names[given.id]
            more = _text(_keyword(node, "prefix") or _keyword(node, "url_prefix"))
            if where in before and more:
                added[where] = more if made == "Flask" else more + before[where]
    before |= added
    found = []
    for name, module in modules.items():
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Call) and _called(node.func) == "mount" and node.args and "html=True" in ast.unparse(node):
                found.append({"path": _join("", _text(node.args[0]) or ""), "page": True, "file": module.path, "line": node.lineno})
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for one in node.decorator_list:
                if not (isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute) and one.func.attr in METHODS and one.args and (name, _called(one.func.value)) in before):
                    continue
                own = _text(one.args[0])
                if own is not None:
                    path = _join(before[(name, _called(one.func.value))], own)
                    code = f"{ast.unparse(one)}\n{ast.get_source_segment(module.text, node) or ''}"
                    found.append({"path": path, "page": _shows(code, path, made == "Flask"), "file": module.path, "line": node.lineno})
    return made, found


def _scripts(directory: Path, scripts: list[tuple[str, str]]) -> tuple[str, list[dict]]:
    try:
        said = json.loads((directory / "package.json").read_text(encoding="utf-8"))
        uses = {**(said.get("dependencies") or {}), **(said.get("devDependencies") or {})}
    except (OSError, ValueError, AttributeError, TypeError):
        return "", []
    if "next" in uses:
        found = []
        for name, _ in scripts:
            if match := NEXT.search(name):
                parts = [part for part in (match[1] or "").split("/") if part and part[0] not in "(@"]
                found.append({"path": "/" + "/".join(parts), "page": match[2] == "page", "file": name, "line": 1})
        return "Next.js", found
    made = next((shown for name, shown in (("express", "Express"), ("fastify", "Fastify"), ("hono", "Hono")) if name in uses), "")
    if not made:
        return "", []
    found = []
    for name, text in scripts:
        places = list(SCRIPT.finditer(text))
        for one, after in zip(places, [*places[1:], None], strict=True):
            code = text[one.start():after.start() if after else one.start() + 2000]
            page = bool(re.search(r"\.(render|sendFile|html)\(", code)) and "api" not in one[2].split("/")
            found.append({"path": one[2], "page": page, "file": name, "line": text.count("\n", 0, one.start()) + 1})
    return made, found
