"""A person's own function, put into one of the agent's files: checked, with its imports merged, and without running it."""

from __future__ import annotations

import ast
import builtins
import keyword
import re

from dock import files
from dock.edit import Field, Project
from dock.edit.source import STANDARD, Source, names_in, option
from dock.files import FileProblem

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
KNOWN = set(dir(builtins)) | {"__name__", "__file__", "__doc__"}
MAX_FOUND = 100
NEW_TOOL = '''def my_tool(text: str) -> str:
    """What it does, and when to use it. The model reads this."""
    return text
'''


def good_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_]\w{0,60}", name) or keyword.iskeyword(name) or keyword.issoftkeyword(name) or not name.isascii():
        raise FileProblem("The name has letters, digits and _, and starts with a letter")
    return name


def python_files(project: Project) -> list[str]:
    return [f["path"] for f in files.listing(project.root) if f["path"].endswith(".py")]


def file_field(project: Project, value: str, when: dict | None = None) -> Field:
    return Field("file", "File", value=value, note="One of the agent's files, or a new one such as steps.py", when=when,
                 choices=[(path, path) for path in python_files(project)])


def module_of(path: str) -> str:
    """How another file imports this one."""
    files.parts_of(path)
    parts = path.removesuffix(".py").split("/")
    if not path.endswith(".py") or not all(p.isidentifier() and not keyword.iskeyword(p) for p in parts) or path.endswith("__init__.py"):
        raise FileProblem("The file is a name such as steps.py, with letters, digits and _")
    return ".".join(parts)


def names_of(node: ast.AST, store: bool) -> set[str]:
    """The names a piece of code makes, or those it uses."""
    found = set()
    for one in ast.walk(node):
        if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Load) != store:
            found.add(one.id)
        elif store and isinstance(one, (*FUNCTIONS, ast.ClassDef)):
            found.add(one.name)
        elif store and isinstance(one, ast.arg):
            found.add(one.arg)
        elif store and isinstance(one, (ast.Import, ast.ImportFrom)):
            found |= {(a.asname or a.name).split(".")[0] for a in one.names}
        elif store and isinstance(one, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and one.name:
            found.add(one.name)
    return found


class Piece:
    """What a person wrote in the code box: imports, perhaps some helpers, and the function itself."""

    def __init__(self, text: str, name: str | None = None) -> None:
        """`name`: what the function is called from now on. Without it, it keeps its own name."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError) as error:
            line = f" in line {error.lineno}" if getattr(error, "lineno", None) else ""
            raise FileProblem(f"The code is not correct Python{line}: {getattr(error, 'msg', error)}") from None
        source = Source("The code", text.rstrip("\n") + "\n")
        source.tree = tree
        made = [n for n in tree.body if isinstance(n, FUNCTIONS)]
        own = next((n for n in made if n.name == name), made[-1] if made else None)
        if own is None:
            raise FileProblem("Write a function: def …")
        self.imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        for one in self.imports:
            source.drop(one)
        self.old, self.name = own.name, good_name(name or own.name)
        if self.name != own.name:
            place = re.compile(r"def\s+").search(source.text, source.at(own.lineno, own.col_offset)).end()
            source.changes.append((place, place + len(own.name), self.name))
            for used in source.used(own.name):
                source.replace(used, self.name)
        self.source, self.own, self.tree = source, own, tree

    @property
    def is_async(self) -> bool:
        return isinstance(self.own, ast.AsyncFunctionDef)

    @property
    def arguments(self) -> list[str]:
        given = self.own.args
        return [a.arg for a in [*given.posonlyargs, *given.args, *given.kwonlyargs]]

    def code(self) -> str:
        return self.source.done().strip("\n") + "\n"

    def makes(self) -> set[str]:
        """The names it adds to the file, beside its imports."""
        found = {n.name for n in self.tree.body if isinstance(n, (*FUNCTIONS, ast.ClassDef))}
        for node in self.tree.body:
            if not isinstance(node, (*FUNCTIONS, ast.ClassDef, ast.Import, ast.ImportFrom)):
                found |= names_of(node, True)
        return found - {self.old} | {self.name}

    def settle(self, target: Source, user: Source, but: str = "") -> None:
        """Takes care of what the code uses: its imports go to the top of `target`, and nothing may be unknown there.

        `user` is the file that will import `target`, so `target` cannot import from it."""
        for one in self.imports:
            for name in one.names:
                target.bring(getattr(one, "module", None), name, getattr(one, "level", 0))
        have = target.bound() | names_of(self.tree, True) | KNOWN | {self.name}
        if clash := sorted((self.makes() & target.bound()) - {but}):
            raise FileProblem(f"{target.path} already uses the name {clash[0]}. Choose another one")
        for name in sorted(names_of(self.tree, False) - have):
            brought = next(((n, a) for n in user.tree.body if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names
                            if (a.asname or a.name).split(".")[0] == name), None)
            if target is not user and brought:
                target.bring(getattr(brought[0], "module", None), brought[1], getattr(brought[0], "level", 0))
            elif target is not user and name in user.bound():
                notes = [a.annotation for a in ast.walk(self.own) if isinstance(a, ast.arg) and a.annotation is not None]
                notes += [self.own.returns] if self.own.returns is not None else []
                inside = {id(n) for note in notes for n in ast.walk(note)}
                if any(id(n) not in inside for n in self.source.used(name)):
                    raise FileProblem(f"{name} is made in {user.path}, which would use {target.path} in turn. Put the function in {user.path}")
                self.unnote(name)
            else:
                raise FileProblem(f"The code uses {name}, which is not made or imported anywhere")

    def unnote(self, name: str) -> None:
        """Leaves out types that only the other file has. They are for people, and Python runs without them."""
        for one in ast.walk(self.own):
            if isinstance(one, ast.arg) and one.annotation is not None and name in names_of(one.annotation, False):
                self.source.changes.append((self.source.at(one.lineno, one.col_offset) + len(one.arg), self.source.span(one.annotation)[1], ""))
        back = self.own.returns
        if back is not None and name in names_of(back, False):
            start = self.source.text.rfind("->", 0, self.source.span(back)[0])
            self.source.changes.append((len(self.source.text[:start].rstrip()), self.source.span(back)[1], ""))


def put_function(project: Project, user: Source, piece: Piece, path: str, before: ast.stmt | None = None, reads: str = "") -> None:
    """Puts the function in the file `path`, and makes it usable in `user`. `before`: where, when that is the same file."""
    if path == user.path:
        piece.settle(user, user)
        if before is None:
            user.add_end(piece.code())
        else:
            user.put_before(before, piece.code())
        return
    module = module_of(path)
    text = project.read(path)
    if text is None and module.split(".")[0] in STANDARD:
        raise FileProblem(f"Python itself has something called {module}. Choose another name for the file")
    if piece.name in user.bound():
        raise FileProblem(f"{user.path} already uses the name {piece.name}. Choose another one")
    target = Source(path, text or "")
    if module_of(user.path) in {n.module for n in ast.walk(target.tree) if isinstance(n, ast.ImportFrom)}:
        raise FileProblem(f"{path} uses {user.path}, so {user.path} cannot use it in turn. Choose another file")
    piece.settle(target, user)
    target.add_end(piece.code())
    project.write(path, target.done())
    user.need(module, piece.name)


def found_functions(project: Project, user: Source, but: set[str]) -> list[tuple[str, str]]:
    """Functions of the agent that a node could run: `path:name`, for a choice."""
    found = []
    own = user.path.removesuffix(".py").replace("/", ".")
    for path in python_files(project):
        try:
            source = user if path == user.path else project.source(path)
            module = "" if path == user.path else module_of(path)
        except FileProblem:
            continue
        brings = {getattr(n, "module", None) for n in ast.walk(source.tree) if isinstance(n, ast.ImportFrom)}
        if source is not user and own in brings:
            continue
        for one in source.tree.body:
            if not isinstance(one, FUNCTIONS) or one.name in but or one.decorator_list:
                continue
            needed = len(one.args.posonlyargs) + len(one.args.args) - len(one.args.defaults)
            first = [a.arg for a in [*one.args.posonlyargs, *one.args.args]]
            if first and needed <= 1 or first[1:2] in (["config"], ["runtime"]) and needed <= 2:
                found.append((f"{path}:{one.name}", f"{one.name}, in {path}" if module else one.name))
    return found[:MAX_FOUND]


def function_in(project: Project, source: Source, name: str) -> tuple[Source, ast.stmt] | None:
    """Where a function of this name is written: in this file, or in the agent's file it is imported from."""
    own = next((n for n in source.tree.body if isinstance(n, FUNCTIONS) and n.name == name), None)
    if own is not None:
        return source, own
    for node in source.tree.body:
        for one in node.names if isinstance(node, ast.ImportFrom) and node.module and not node.level else ():
            if (one.asname or one.name) == name and (path := project.module(node.module)):
                try:
                    there = project.source(path)
                except FileProblem:
                    return None
                own = next((n for n in there.tree.body if isinstance(n, FUNCTIONS) and n.name == one.name), None)
                return (there, own) if own is not None else None
    return None


def text_of(source: Source, function: ast.stmt) -> str:
    start, end = source.whole_lines(function)
    return source.text[start:end].strip("\n")


def change_function(project: Project, user: Source, source: Source, function: ast.stmt, text: str) -> None:
    """Replaces the whole function. `source` is written here only when it is another file than `user`."""
    piece = Piece(text)
    if piece.name != function.name:
        raise FileProblem(f"Keep the name {function.name}. Other code uses it")
    piece.settle(source, source, but=function.name)
    source.replace_lines(function, piece.code())
    if source is not user:
        project.write(source.path, source.done())
        project.source(source.path)


# ---------- tools ----------


def tool_fields(project: Project, owners: list[tuple[str, str]], label: str) -> list[Field]:
    return [Field("code", "Function", "code", NEW_TOOL), file_field(project, "tools.py"),
            Field("owner", label, "choice", owners[0][0], choices=owners)]


def new_tool(project: Project, user: Source, values: dict, decorator: str, before: ast.stmt | None = None) -> str:
    """Writes a tool of the person's own, and returns its name."""
    piece = Piece(values["code"])
    if not ast.get_docstring(piece.own):
        raise FileProblem("Say in the first line of the function what the tool does, between three quotes. The model reads it")
    if decorator and not piece.own.decorator_list:
        module, _, name = decorator.removeprefix("from ").partition(" import ")
        start = piece.source.whole_lines(piece.own)[0]
        piece.source.changes.append((start, start, f"@{name}\n"))
        piece.imports.append(ast.parse(f"from {module} import {name}").body[0])
    put_function(project, user, piece, values["file"], before)
    return piece.name


def can_take(call: ast.Call) -> bool:
    """Whether the tools of a call are a plain list, or not there yet."""
    value = option(call, "tools")
    return value is None or names_in(value) is not None
