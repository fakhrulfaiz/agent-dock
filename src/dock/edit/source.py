"""Changing Python source by its places, so everything that is not changed stays as its author wrote it."""

from __future__ import annotations

import ast
import re
import sys
import textwrap

from dock.files import FileProblem

STANDARD = sys.stdlib_module_names
LOCAL = ("tools", "dock_tools")  # the agent's own file and that of agent-dock, after the packages


def text_in(node: ast.AST | None) -> str | None:
    """The text a piece of source stands for, when it is written out there."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def called(node: ast.AST) -> str:
    """The last name of what is called: `Agent` for Agent(…) and crewai.Agent(…)."""
    function = node.func if isinstance(node, ast.Call) else None
    function = function.value if isinstance(function, ast.Subscript) else function  # Agent[Context](…)
    return function.attr if isinstance(function, ast.Attribute) else function.id if isinstance(function, ast.Name) else ""


def option(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def from_server(node: ast.AST) -> str | None:
    """The MCP server of `*mcp_tools("github")` in a list of tools."""
    call = node.value if isinstance(node, ast.Starred) else None
    return text_in(call.args[0]) if called(call) == "mcp_tools" and len(call.args) == 1 else None


def names_in(node: ast.AST | None) -> list[str] | None:
    """The names of a list such as [a, b], or None when it is anything else. What is not a name, such as Tool(a), comes as its code."""
    if isinstance(node, (ast.List, ast.Tuple)) and not any(isinstance(e, ast.Starred) and called(e.value) != "mcp_tools" for e in node.elts):
        return [ast.unparse(e) for e in node.elts]
    return None


class Source:
    """One file. Changes are collected by place and made together."""

    def __init__(self, path: str, text: str) -> None:
        self.path, self.text = path, text
        try:
            self.tree = ast.parse(text)
        except (SyntaxError, ValueError):
            raise FileProblem(f"{path} is not correct Python now. Put it right in the code first", 422) from None
        self.lines = text.split("\n")
        self.starts = [0]
        for line in self.lines:
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.changes: list[tuple[int, int, str]] = []
        self.imports: dict[str, set[str]] = {}  # by module, what it still needs
        self.modules: set[str] = set()
        self.ends: list[str] = []
        self.inside: ast.FunctionDef | ast.AsyncFunctionDef | None = None  # the function whose lines are changed, such as one that builds a graph
        self.others: set[str] = set()  # whole lines of other imports, such as `import numpy as np`

    # ---------- places ----------

    def at(self, line: int, column: int) -> int:
        """`column` counts bytes, as ast does."""
        return self.starts[line - 1] + len(self.lines[line - 1].encode()[:column].decode())

    def span(self, node: ast.AST) -> tuple[int, int]:
        return self.at(node.lineno, node.col_offset), self.at(node.end_lineno, node.end_col_offset)

    def of(self, node: ast.AST) -> str:
        start, end = self.span(node)
        return self.text[start:end]

    def first_line(self, node: ast.AST) -> int:
        return min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])

    def whole_lines(self, node: ast.AST) -> tuple[int, int]:
        """From the start of its first line to the start of the line after it."""
        start, end = self.starts[self.first_line(node) - 1], min(self.starts[node.end_lineno], len(self.text))
        before = "" if getattr(node, "decorator_list", None) else self.text[start:self.at(node.lineno, node.col_offset)]
        after = self.text[self.at(node.end_lineno, node.end_col_offset):end].strip()
        if before.strip() or (after and not after.startswith("#")):
            raise FileProblem(f"Line {node.lineno} of {self.path} has more than one thing on it. Change it in the code", 422)
        return start, end

    # ---------- changes ----------

    def replace(self, node: ast.AST, text: str) -> None:
        self.changes.append((*self.span(node), text))

    def placed(self, node: ast.AST, text: str) -> str:
        """Lines beside a line of `inside` start where that one does."""
        return textwrap.indent(text, " " * node.col_offset) if self.inside and node in self.inside.body else text

    def replace_lines(self, node: ast.AST, text: str) -> None:
        self.changes.append((*self.whole_lines(node), self.placed(node, text)))

    def drop(self, node: ast.AST) -> None:
        """Removes a statement, and the empty lines before it when it stood apart."""
        start, end = self.whole_lines(node)
        if self.text[end:end + 1] in ("\n", ""):
            while start > 1 and self.text[start - 2:start] == "\n\n":
                start -= 1
        self.changes.append((start, end, ""))

    def add_before(self, node: ast.AST, text: str) -> None:
        start, _ = self.whole_lines(node)
        self.changes.append((start, start, text))

    def add_after(self, node: ast.AST, text: str) -> None:
        _, end = self.whole_lines(node)
        text = self.placed(node, text)
        self.changes.append((end, end, text if self.text[:end].endswith("\n") else "\n" + text))

    def put_before(self, node: ast.AST, code: str) -> None:
        """Adds functions or constants before a statement, apart from what is around them."""
        if self.inside and node in self.inside.body:
            node = self.inside
        above = self.text[:self.whole_lines(node)[0]]
        self.add_before(node, "\n" * (3 - len(above) + len(above.rstrip("\n")) if above.strip() else 0) + code + "\n\n")

    def add_end(self, code: str) -> None:
        """Adds functions at the end of the file, after everything else that changes."""
        self.ends.append(code)

    def done(self) -> str:
        """The text with all changes. The later ones at one place come after the earlier ones."""
        for name in sorted(self.modules):
            self._import_module(name)
        for module, names in sorted(self.imports.items()):
            self._import(module, sorted(names))
        for line in sorted(self.others):
            imports = self._plain_imports()
            if imports:
                self.add_after(imports[-1], line + "\n")
            else:
                self._first(line + "\n")
        self.modules, self.imports, self.others = set(), {}, set()
        ordered = sorted(self.changes, key=lambda c: (c[0], c[1]))
        if any(a[1] > b[0] for a, b in zip(ordered, ordered[1:])):
            raise FileProblem(f"{self.path} is written in a way that cannot be changed here. Change it in the code", 422)
        text, last = "", 0
        for start, end, new in ordered:
            text, last = text + self.text[last:start] + new, end
        text += self.text[last:]
        for code in self.ends:
            text = (text.rstrip("\n") + "\n\n\n" if text.strip() else "") + code
        return text

    # ---------- parts of calls ----------

    def set_option(self, call: ast.Call, name: str, text: str) -> None:
        """Gives `name=` of a call a new value, or adds it as the last one."""
        value = option(call, name)
        if value is not None:
            self.replace(value, text)
            return
        given = [*call.args, *(k.value for k in call.keywords)]
        _, end = self.span(call)
        if not given:
            self.changes.append((end - 1, end - 1, f"{name}={text}"))
            return
        last = max(self.span(g)[1] for g in given)
        first = call.keywords[0] if call.keywords else given[0]
        if first.lineno == call.lineno:
            self.changes.append((last, last, f", {name}={text}"))
        else:  # each on its own line
            self.changes.append((last, last, f",\n{' ' * first.col_offset}{name}={text}"))

    def drop_option(self, call: ast.Call, name: str) -> None:
        keyword = next((k for k in call.keywords if k.arg == name), None)
        if keyword is None:
            return
        start, end = self.span(keyword)
        if match := re.match(r"\s*,", self.text[end:]):
            end += match.end()
            line = self.text.rfind("\n", 0, start) + 1
            if not self.text[line:start].strip() and self.text[end:end + 1] == "\n":
                start, end = line, end + 1
            elif self.text[end:end + 1] == " ":
                end += 1
        else:
            start = len(self.text[:start].rstrip().removesuffix(","))
        self.changes.append((start, end, ""))

    def set_list(self, node: ast.AST, items: list[str]) -> None:
        """New elements for a list, on one line or on several, as it was. Those that were there stay as they were written."""
        wrote = {ast.unparse(e): self.text[slice(*self.span(e))] for e in node.elts}
        items = [wrote.get(item, item) for item in items]
        lone = isinstance(node, ast.Tuple) and len(items) == 1
        open_, close = ("(", ")") if isinstance(node, ast.Tuple) else ("[", "]")
        if node.lineno == node.end_lineno or not node.elts:
            self.replace(node, f"{open_}{', '.join(items)}{',' if lone else ''}{close}")
            return
        inner = " " * node.elts[0].col_offset if node.elts[0].lineno != node.lineno else " " * (node.col_offset + 4)
        outer = re.match(r"\s*", self.lines[node.end_lineno - 1])[0]
        self.replace(node, f"{open_}\n" + "".join(f"{inner}{item},\n" for item in items) + f"{outer}{close}")

    # ---------- names ----------

    def bound(self) -> set[str]:
        """The names the file has at its top level, and those of `inside`, which would hide them."""
        inside = ast.walk(self.inside) if self.inside else ()
        found = {n.id for n in inside if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        for node in self.tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                found |= {(a.asname or a.name).split(".")[0] for a in node.names}
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.add(node.name)
            else:
                found |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        return found

    def used(self, name: str) -> list[ast.Name]:
        return [n for n in ast.walk(self.tree) if isinstance(n, ast.Name) and n.id == name]

    def _from(self, module: str) -> list[ast.ImportFrom]:
        return [n for n in self.tree.body if isinstance(n, ast.ImportFrom) and not n.level and n.module == module]

    def need(self, module: str, *names: str) -> None:
        """Imports what is not there yet. A name that means something else in this file is refused."""
        there = {a.name for node in self._from(module) for a in node.names if a.asname in (None, a.name)}
        bound = self.bound()
        for name in names:
            if name in there:
                continue
            if name in bound:
                raise FileProblem(f"{self.path} uses the name {name} for something else. Change it in the code", 422)
            self.imports.setdefault(module, set()).add(name)

    def bring(self, module: str | None, name: ast.alias, level: int = 0) -> None:
        """The import of another piece of code, here. `module` None: `import x`."""
        if module == "__future__":
            return
        plain = not name.asname and not level and name.name != "*" and not (module is None and "." in name.name)
        own = (name.asname or name.name).split(".")[0]
        if plain and module is None:
            if own in self.bound() and not any(isinstance(n, ast.Import) and any(a.name == own and not a.asname for a in n.names) for n in self.tree.body):
                raise FileProblem(f"{self.path} uses the name {own} for something else. Change it in the code", 422)
            self.need_module(own)
        elif plain:
            self.need(module, own)
        else:
            line = ast.unparse(ast.Import([name]) if module is None and not level else ast.ImportFrom(module, [name], level))
            if own in self.bound() and line not in [ast.unparse(n) for n in self.tree.body]:
                raise FileProblem(f"Write the import {line} in {self.path} first", 422)
            if own not in self.bound():
                self.others.add(line)

    def need_module(self, name: str) -> None:
        if name not in self.bound():
            self.modules.add(name)

    def _plain_imports(self) -> list[ast.stmt]:
        return [n for n in self.tree.body if isinstance(n, (ast.Import, ast.ImportFrom)) and getattr(n, "module", "") != "__future__"]

    def _import(self, module: str, names: list[str]) -> None:
        there = next(iter(self._from(module)), None)
        if there and there.lineno == there.end_lineno and "#" not in self.lines[there.lineno - 1]:
            listed = [f"{a.name} as {a.asname}" if a.asname else a.name for a in there.names] + names
            # Constants, then classes, then functions, as most people sort them.
            listed.sort(key=lambda n: (not n.split()[0].isupper(), not n[0].isupper(), n))
            self.replace(there, f"from {module} import {', '.join(listed)}")
            return
        line = f"from {module} import {', '.join(names)}\n"
        if there:
            self.add_after(there, line)
            return
        imports = self._plain_imports()
        # Before the first of its own block that sorts after it, so the imports stay in order.
        if module.split(".")[0] in STANDARD and imports:
            mine = [n for n in imports if (n.module or "" if isinstance(n, ast.ImportFrom) else n.names[0].name).split(".")[0] in STANDARD]
            self.add_after(mine[-1], line) if mine else self.add_before(imports[0], line + "\n")
            return
        own = module.split(".")[0] not in LOCAL
        block = [n for n in imports if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] not in (*STANDARD, *LOCAL)] if own else []
        later = next((n for n in block if (n.module or "") > module), None)
        if later:
            self.add_before(later, line)
        elif block or imports:
            apart = not block and (not own or isinstance(imports[-1], ast.Import) or (imports[-1].module or "").split(".")[0] in STANDARD)
            self.add_after((block or imports)[-1], ("\n" if apart else "") + line)
        else:
            self._first(line)

    def _first(self, line: str) -> None:
        """Puts a line at the top, after what a file may say about itself."""
        body = self.tree.body
        head = [n for n in body[:1] if text_in(getattr(n, "value", None)) is not None] + [n for n in body if isinstance(n, ast.ImportFrom) and n.module == "__future__"]
        if head:
            self.add_after(head[-1], "\n" + line)
        else:
            self.changes.append((0, 0, line + ("\n" if body else "")))

    def _import_module(self, name: str) -> None:
        first = next(iter(self._plain_imports()), None)
        if first is None:
            self._first(f"import {name}\n")
            return
        apart = isinstance(first, ast.ImportFrom) and (first.module or "").split(".")[0] not in STANDARD
        self.add_before(first, f"import {name}\n" + ("\n" if apart else ""))
