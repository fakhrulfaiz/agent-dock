"""Packages and models too big to download only to see an agent. Set up leaves them out and loads the agent with stand-ins
(worker/_dock_stand_ins.py), so its graph shows first. A person then has them installed. See docs/admin-page.md."""

from __future__ import annotations

import ast
import platform
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dock import files
from dock.edit.source import called, option, text_in

LARGE = 100 * 1024 * 1024  # one package
NOTABLE = 10 * 1024 * 1024  # one that only a package left out needs; smaller ones are installed, as code may import them itself
# What a package is called in code, when that is not its name.
MODULES = {
    "opencv-python": "cv2", "opencv-python-headless": "cv2", "opencv-contrib-python": "cv2", "faiss-cpu": "faiss", "faiss-gpu": "faiss", "scikit-learn": "sklearn",
    "openai-whisper": "whisper", "llama-cpp-python": "llama_cpp", "tensorflow-cpu": "tensorflow", "unsloth-zoo": "unsloth", "pytorch-lightning": "pytorch_lightning",
    "llama-index-embeddings-huggingface": "llama_index.embeddings.huggingface", "llama-index-llms-huggingface": "llama_index.llms.huggingface",
}
# They get models from the internet, or do not work without a package that is left out.
LOADERS = ("transformers", "sentence_transformers", "langchain_huggingface", "fastembed", "whisper", "faster_whisper", "diffusers")
# Calls that load a model on this computer, and where a file must import them from when the name alone does not say it.
LOADS = {
    "from_pretrained": "", "from_model_id": "", "SentenceTransformer": "", "CrossEncoder": "", "HuggingFaceEmbeddings": "", "HuggingFaceBgeEmbeddings": "",
    "HuggingFaceEmbedding": "", "HuggingFaceCrossEncoder": "", "TextEmbedding": "fastembed", "WhisperModel": "faster_whisper", "load_model": "whisper",
    "pipeline": "transformers", "snapshot_download": "", "hf_hub_download": "",
}


@dataclass
class Light:
    """What one look leaves out."""

    models: list[str] = field(default_factory=list)
    packages: list[dict] = field(default_factory=list)  # {"name", "size"}: the big ones, without those that only come with another
    skip: list[str] = field(default_factory=list)  # all that are not installed
    size: int = 0  # of those, in bytes

    @property
    def stand_ins(self) -> list[str]:
        if not self.skip and not self.models:
            return []
        return list(dict.fromkeys([*(MODULES.get(name, name.replace("-", "_")) for name in self.skip), *LOADERS]))

    def for_page(self) -> dict | None:
        return {"packages": self.packages, "models": self.models, "size": self.size} if self.skip or self.models else None

    def read(self, lock: Path, needed: tuple[str, ...]) -> None:
        """`needed`: the packages of the framework, which stay, as nothing can be shown without them."""
        try:
            self.packages, self.skip, self.size = left_out(tomllib.loads(lock.read_text(encoding="utf-8")), {name_of(one) for one in needed})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):  # another version of uv; then everything is installed
            self.packages, self.skip, self.size = [], [], 0


def name_of(requirement: str) -> str:
    return re.split(r"[^\w.-]", requirement, maxsplit=1)[0].lower().replace("_", "-")


def left_out(lock: dict, needed: set[str]) -> tuple[list[dict], list[str], int]:
    """From uv.lock, which knows the size of every package before it is downloaded: the big ones, all that can wait with them, and their size."""
    size, wants, roots = {}, {}, set()
    for one in lock["package"]:
        name = one["name"]
        size[name] = max(size.get(name, 0), size_here(one))
        source = one.get("source", {})
        own = source.get("virtual") == "." or source.get("editable") == "."
        listed = [*one.get("dependencies", []), *(d for group in one.get("optional-dependencies", {}).values() for d in group),
                  *(d for group in (one.get("dev-dependencies", {}).values() if own else ()) for d in group)]
        wants.setdefault(name, set()).update(d["name"] for d in listed if applies(d.get("marker")))
        if own:
            roots.add(name)

    def reached(start: set[str], without: set[str] = frozenset()) -> set[str]:
        found, todo = set(), [name for name in start if name not in without]
        while todo:
            if (name := todo.pop()) not in found:
                found.add(name)
                todo += [d for d in wants.get(name, ()) if d not in without]
        return found

    all_, stay = reached(roots), reached(needed) | roots
    out = big = {name for name in all_ - roots if size[name] >= LARGE}
    if not big:
        return [], [], 0
    while more := {name for name in all_ - stay - out if wants[name] & out}:  # they cannot be imported without it
        out = out | more
    rest = all_ - reached(roots, out) - out
    skip = sorted(out | {name for name in rest if size[name] >= NOTABLE})
    named = [n for n in big if not any(n in reached({other}) and other not in reached({n}) for other in big - {n})]  # not the parts of another
    return [{"name": n, "size": size[n]} for n in sorted(named, key=lambda n: -size[n])], skip, sum(size[n] for n in skip)


def size_here(package: dict) -> int:
    """Of its download for this computer."""
    machine = {"amd64": "x86_64", "arm64": "arm64|aarch64", "aarch64": "arm64|aarch64"}.get(platform.machine().lower(), platform.machine().lower())
    system = {"linux": "linux", "darwin": "macosx", "win32": "win"}.get(sys.platform, "linux")
    machine = f"{machine}|universal2" if system == "macosx" else "amd64" if system == "win" and machine == "x86_64" else machine
    sizes = []
    for wheel in package.get("wheels", []):
        tag = (wheel.get("url") or wheel.get("path") or wheel.get("filename") or "").rpartition("/")[2].removesuffix(".whl").rpartition("-")[2]
        if tag == "any" or system in tag and re.search(machine, tag):
            sizes.append(wheel.get("size") or 0)
    return max(sizes) if sizes else package.get("sdist", {}).get("size") or 0


def applies(marker: str | None) -> bool:
    if marker is None:
        return True
    try:
        from packaging.markers import Marker

        return Marker(marker).evaluate({"extra": ""})
    except Exception:  # not installed, or written in a way of uv's own
        return True


def local_models(root: Path) -> list[str]:
    """Models that its code loads on this computer, by the names it writes."""
    found = {}
    for one in files.listing(root):
        if not one["path"].endswith(".py"):
            continue
        try:
            tree = ast.parse(files.read(root, one["path"])["text"])
        except (SyntaxError, ValueError, files.FileProblem):
            continue
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            where = LOADS.get(called(call))
            if where is None or where and where not in imported:
                continue
            said = [option(call, name) for name in ("model", "model_name", "model_id", "repo_id", "model_size_or_path")]
            if called(call) != "pipeline":
                said += call.args[:1]
            if name := next(filter(None, map(text_in, said)), None):
                found[name] = True
    return list(found)[:20]
