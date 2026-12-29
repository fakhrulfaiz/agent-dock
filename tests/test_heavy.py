"""An agent with big packages or local models shows its graph before they are downloaded."""

import asyncio
import subprocess
import sys

from dock import heavy, waiting
from dock.agents import load_agent
from dock.process import Inspector
from helpers import write_agent

MB = 1024 * 1024


def package(name, size, *wants, **more):
    return {"name": name, "wheels": [{"url": f"https://x/{name}-1-py3-none-any.whl", "size": size}], "dependencies": [{"name": w} for w in wants], **more}


def test_only_what_is_big_and_what_needs_it_waits():
    lock = {"package": [
        package("mine", 0, "langgraph", "sentence-transformers", "pandas", source={"virtual": "."}),
        package("langgraph", MB, "pydantic"), package("pydantic", MB), package("pandas", 12 * MB, "numpy"), package("numpy", 20 * MB),
        package("sentence-transformers", MB, "torch", "numpy", "scipy"), package("torch", 800 * MB, "nvidia-cuda", "sympy"),
        package("nvidia-cuda", 600 * MB), package("scipy", 35 * MB), package("sympy", 6 * MB),
    ]}
    big, skip, size = heavy.left_out(lock, {"langgraph"})
    assert [one["name"] for one in big] == ["torch"]
    assert skip == ["nvidia-cuda", "scipy", "sentence-transformers", "torch"] and size == 1436 * MB


def test_a_framework_is_never_left_out():
    lock = {"package": [package("mine", 0, "crewai", source={"virtual": "."}), package("crewai", MB, "chroma"), package("chroma", 200 * MB)]}
    assert "crewai" not in heavy.left_out(lock, {"crewai"})[1]


def test_local_models_are_found(tmp_path):
    (tmp_path / "a.py").write_text(
        'from transformers import pipeline, AutoModel\nfrom other import load_model\nAutoModel.from_pretrained("BAAI/bge")\n'
        'pipeline("text-generation", model="gpt2")\nload_model("no")\nHuggingFaceEmbeddings(model_name="minilm")\n', encoding="utf-8")
    assert sorted(heavy.local_models(tmp_path)) == ["BAAI/bge", "gpt2", "minilm"]


def test_code_can_be_imported_with_stand_ins():
    code = """
import sys; sys.path.insert(0, "src/dock/worker")
import _dock_stand_ins; _dock_stand_ins.use(["torch", "transformers"])
import torch, torch.nn as nn
from torch.utils.data import DataLoader
from transformers import AutoModel
class Net(nn.Module):
    def __init__(self):
        super().__init__(); self.a = nn.Linear(1, 2)
@torch.no_grad()
def f(): return 7
device = "cuda" if torch.cuda.is_available() else "cpu"
model = AutoModel.from_pretrained("x").to(device).eval()
Net()(model)
assert device == "cpu" and f() == 7
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


LOCAL = """
from sentence_transformers import SentenceTransformer
from langgraph.graph import START, MessagesState, StateGraph

model = SentenceTransformer("all-MiniLM-L6-v2")

def find(state):
    return {"messages": [("ai", str(model.encode("x")))]}

builder = StateGraph(MessagesState)
builder.add_node("find", find)
builder.add_edge(START, "find")
"""


def test_its_graph_shows_and_it_waits_until_all_is_there(tmp_path):
    asyncio.run(its_graph(tmp_path))


async def its_graph(tmp_path):
    write_agent(tmp_path / "agents", "talk", LOCAL)
    state = tmp_path / "state"
    waiting.hold(state, "talk")
    agent, inspector = load_agent(tmp_path / "agents", "talk"), Inspector(state)
    found = await inspector.look(agent, fresh=True)
    assert found["ok"] and found["new"] and "find" in str(found["graph"]), found
    assert found["waits"]["models"] == ["all-MiniLM-L6-v2"]
    assert waiting.held(state, "talk")["graph"] == found["graph"]

    whole = await inspector.look(agent, fresh=True, whole=True)  # sentence_transformers is not there for real
    assert not whole["ok"] and "sentence_transformers" in whole["problem"]
    assert waiting.held(state, "talk")["graph"] == found["graph"]
