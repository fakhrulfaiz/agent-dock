"""An agent from a Jupyter notebook, in the shapes that people publish."""

import json

import pytest

from dock.bring import bring, recognise
from dock.edit import Project
from dock.files import FileProblem
from dock.notebooks import convert
from dock.repositories import Address, Looked, Repositories, read
from helpers import reply_of

KEY = "sk-proj-Zq8vN3kLm5Rt7Yw2Bx4Cd6Ef"
PLAIN_KEY = "a81f3c9d0b7e4652"  # nothing about it says that it is a key, only what it is given to


def notebook(*cells, **about) -> str:
    code = [{"cell_type": "code", "source": c.splitlines(keepends=True), "outputs": [{"text": KEY}], "metadata": {}} for c in cells]
    return json.dumps({"cells": [{"cell_type": "markdown", "source": "# A tutorial"}, *code], "metadata": {"language_info": {"name": "python"}}, "nbformat": 4} | about)


TUTORIAL = (
    "%%capture\n%pip install -U --quiet langgraph==1.3.5 'httpx==0.28.1' \\\n    rich 2>/dev/null\n!pip install -r more.txt ./local git+https://example.com/x.git",
    "import getpass\nimport os\n\ndef _set_env(var: str):\n    if not os.environ.get(var):\n        os.environ[var] = getpass.getpass(f\"{var}: \")\n\n_set_env(\"SHOP_API_KEY\")",
    "%%writefile words.py\ndef greet(text):\n    return \"got \" + text\n",
    "from typing import TypedDict\n\nfrom langgraph.graph import END, START, StateGraph\n\nfrom words import greet\n\n\nclass State(TypedDict):\n    text: str\n\n\n"
    "def work(state):\n    return {\"text\": greet(state[\"text\"])}",
    "builder = StateGraph(State)\nbuilder.add_node(\"work\", work)\nbuilder.add_edge(START, \"work\")\nbuilder.add_edge(\"work\", END)\ngraph = builder.compile()",
    "from IPython.display import Image, display\n\ntry:\n    display(Image(graph.get_graph().draw_mermaid_png()))\nexcept Exception:\n    pass",
    "result = graph.invoke({\"text\": \"hi\"})\nresult[\"text\"];",
    "def ask(text):\n    for step in graph.stream({\"text\": text}):\n        print(step)\n\nwhile True:\n    said = input(\"You: \")\n    if said == \"q\":\n        break\n    ask(said)\nask(\"once\")",
)


def test_an_agent_from_a_notebook_loads_and_answers(server, tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    (code / "tutorial.ipynb").write_text(notebook(*TUTORIAL), encoding="utf-8")
    dock = server({"DOCK_EDIT": "1", "SHOP_API_KEY": "made-up"})
    made = dock.http.post("/bring", json={"path": str(code), "id": "shop", "name": "Shop"}, timeout=60)
    assert made.status_code == 200, made.text
    folder = tmp_path / "agents/shop"
    about, agent = (folder / "agent.yaml").read_text(encoding="utf-8"), (folder / "agent.py").read_text(encoding="utf-8")
    assert "framework: langgraph" in about and "entry: 'agent:builder'" in about and "env: [SHOP_API_KEY]" in about and "made from tutorial.ipynb" in about
    assert (folder / "words.py").read_text(encoding="utf-8").startswith("def greet") and (folder / "tutorial.ipynb").is_file()
    project = (folder / "pyproject.toml").read_text(encoding="utf-8")
    assert '"httpx==0.28.1"' in project and '"rich"' in project and project.count("langgraph==") == 1 and "more.txt" not in project and "example.com" not in project
    for left in ("# Left out: try:", '# Left out: result = graph.invoke({"text": "hi"})', '# Left out: result["text"]', "# Left out: while True:", '# Left out: ask("once")'):
        assert left in agent, agent
    assert "getpass.getpass(" not in agent and "# Cell 6" in agent and "%pip install" in agent
    loaded = dock.http.get("/agents/shop/inside?fresh=1", timeout=120).json()
    assert loaded["ok"], f"{loaded}\n{agent}\n{project}"
    assert reply_of(dock.send("shop", "c", "hi")) == "got hi"


def test_a_key_written_in_a_notebook_is_not_copied(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    target.mkdir()
    (source / "a.ipynb").write_text(notebook(
        f'%env OPENAI_API_KEY={KEY}\n!export SHOP_TOKEN={PLAIN_KEY}\nimport os\nos.environ["OPENAI_API_KEY"] = "{KEY}"\nos.environ["LANGSMITH_TRACING"] = "true"\n# tavily_api_key = "{PLAIN_KEY}"',
        f'from tavily import TavilyClient\nfrom langchain_openai import ChatOpenAI\nclient = TavilyClient(api_key="{PLAIN_KEY}")\nllm = ChatOpenAI(model="gpt-4o-mini", api_key="{KEY}")\n'
        f'HEADERS = {{"Authorization": f"Bearer {KEY}"}}\nOTHER = "{KEY}"',
        f'def broken(:\n    api_key = "{PLAIN_KEY}"',
        f"%%writefile helper.py\nSEARCH_API_KEY = '{PLAIN_KEY}'\n",
        "from langgraph.prebuilt import create_react_agent\nagent = create_react_agent(llm, [])",
    ), encoding="utf-8")
    bring(source, target, "a", "A")
    for path in target.iterdir():
        if path.suffix != ".ipynb":
            text = path.read_text(encoding="utf-8")
            assert KEY not in text and PLAIN_KEY not in text, f"{path.name}:\n{text}"
    agent, about = (target / "agent.py").read_text(encoding="utf-8"), (target / "agent.yaml").read_text(encoding="utf-8")
    assert 'api_key=os.environ["TAVILY_API_KEY"]' in agent and 'api_key=os.environ["OPENAI_API_KEY"]' in agent
    assert 'os.environ["SEARCH_API_KEY"]' in (target / "helper.py").read_text(encoding="utf-8") and "import os" in (target / "helper.py").read_text(encoding="utf-8")
    for name in ("OPENAI_API_KEY", "SHOP_TOKEN", "TAVILY_API_KEY", "SEARCH_API_KEY"):
        assert name in about
    assert "LANGSMITH_TRACING" not in about and "A key is written in the notebook" in about
    compile(agent, "agent.py", "exec")


def test_what_is_left_out_and_what_stays():
    made = convert(notebook(
        "?print\nlen?\nfiles = !ls\nif files:\n    !echo hi\n%matplotlib inline\ntext = '''\n!not a command\n'''\nprint(text)",
        "%%bash\nrm -rf /",
        "from google.colab import userdata, drive\ndrive.mount('/content/drive')\nkey = userdata.get('MY_KEY')\nimport getpass\npassword = getpass.getpass('Password: ')",
        "x = 1; print(x)\nx;\nawait something()\nclass A:\n    def go(self):\n        return llm.invoke('a')\n\ndef main():\n    llm.invoke('b')\n\nif __name__ == \"__main__\":\n    main()",
        "out = main()\nfinal = out['a'].b\nfinal.pretty_print()\nfor m in out['messages']:\n    m.pretty_print()\ny = client.chat.completions.create(model='x')\nz = 2",
        "from __future__ import annotations\nfor m in range(3):\n    z += m\nindex(sort_key=\"created_at\", password=\"postgres\", url=\"postgresql://x\")\nq = 3",
    ).encode(), "a.ipynb")
    code = made.code
    compile(code, "agent.py", "exec")
    lines = [line for line in code.splitlines() if line and not line.startswith("#")]
    assert lines == [
        "from __future__ import annotations", "import os", "text = '''", "!not a command", "'''", "pass  # Left out: from google.colab import userdata, drive", 'key = os.environ["MY_KEY"]', "import getpass", 'password = os.environ["PASSWORD"]', "x = 1",
        "class A:", "    def go(self):", "        return llm.invoke('a')", "def main():", "    llm.invoke('b')", 'if __name__ == "__main__":', "    main()", "z = 2", "for m in range(3):", "    z += m", 'index(sort_key="created_at", password="postgres", url="postgresql://x")', "q = 3",
    ], code
    assert "if files:" in code and "rm -rf" not in code and "# Left out: a %%bash cell" in code and made.variables == ["MY_KEY", "PASSWORD"]


@pytest.mark.parametrize("path", ["../out.py", "/tmp/out.py", ".env", "a/../../out.py", "agent.yaml", "there.py", "link/out.py"])
def test_a_file_of_a_notebook_stays_in_the_folder(tmp_path, path):
    source, target, outside = tmp_path / "source", tmp_path / "work/target", tmp_path / "outside"
    for folder in (source, target, outside):
        folder.mkdir(parents=True)
    (source / "there.py").write_text("OLD = 1\n", encoding="utf-8")
    (source / "link").symlink_to(outside, target_is_directory=True)
    (source / "a.ipynb").write_text(notebook(f"%%writefile {path}\nNEW = 1\n", "from langgraph.graph import StateGraph\ngraph = StateGraph(dict)"), encoding="utf-8")
    bring(source, target, "a", "A")
    assert (target / "there.py").read_text(encoding="utf-8") == "OLD = 1\n"
    assert not list(outside.iterdir()) and not (tmp_path / "work/out.py").exists() and not (target / ".env").exists()
    assert recognise(Project(target))[:2] == ("langgraph", "agent:graph")


def test_which_notebook_is_taken(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    (source / "deeper").mkdir(parents=True)
    target.mkdir()
    agent = "from langgraph.graph import StateGraph\n{} = StateGraph(dict)"
    old = {"nbformat": 3, "metadata": {}, "worksheets": [{"cells": [{"cell_type": "code", "language": "python", "input": agent.format("graph")}]}]}
    (source / "a.ipynb").write_text("{broken", encoding="utf-8")
    (source / "bb.ipynb").write_text(notebook("x = 1"), encoding="utf-8")
    (source / "deeper/c.ipynb").write_text(notebook(agent.format("deep")), encoding="utf-8")
    (source / "old.ipynb").write_text(json.dumps(old) + " " * 600_000, encoding="utf-8")  # larger than the files that the page opens
    (source / "agent.py").write_text("HELP = 1\n", encoding="utf-8")
    bring(source, target, "a", "A")
    assert recognise(Project(target))[:2] == ("langgraph", "notebook_agent:graph")
    assert (target / "old.ipynb").stat().st_size > 600_000 and (target / "agent.py").read_text(encoding="utf-8") == "HELP = 1\n"


def test_a_repository_with_only_a_notebook_in_a_folder(tmp_path):
    repositories, place = Repositories(tmp_path / "looked"), tmp_path / "one"
    (place / "code/talk").mkdir(parents=True)
    (place / "code/talk/a.ipynb").write_text(notebook("from langgraph.graph import StateGraph\ngraph = StateGraph(dict)"), encoding="utf-8")
    seen = repositories._see(Looked(Address("https://example.com/a/b"), place, "0" * 40), None)
    assert (seen["folder"], seen["folders"], seen["agent"]["entry"]) == ("talk", ["talk"], "agent:graph"), seen
    assert {"agent.py", "agent.yaml", "a.ipynb"} <= {f["path"] for f in seen["files"]}


def test_a_notebook_that_is_sent(server, tmp_path):
    dock = server({"DOCK_EDIT": "1"})
    text = notebook("from langgraph.graph import StateGraph\ngraph = StateGraph(dict)", padding="x" * (5 * 1024 * 1024))  # with outputs they are large
    post = lambda name: dock.http.post("/bring", json={"id": "sent", "name": "Sent", "notebook": {"name": name, "text": text}}, timeout=60)  # noqa: E731
    assert post("agent.py").status_code == 400
    made = post("..\\../My tutorial.ipynb")
    assert made.status_code == 200, made.text
    assert {"agent.py", "agent.yaml", "My tutorial.ipynb"} <= {f.name for f in (tmp_path / "agents/sent").iterdir()}


def test_the_address_of_one_notebook(tmp_path):
    repositories, place = Repositories(tmp_path / "looked"), tmp_path / "one"
    (place / "code/talk").mkdir(parents=True)
    (place / "code/talk/helper.py").write_text("from langgraph.graph import StateGraph\nother = StateGraph(dict)\n", encoding="utf-8")
    for name in ("a", "b"):
        (place / f"code/talk/{name}.ipynb").write_text(notebook(f"from langgraph.graph import StateGraph\n{name} = StateGraph(dict)"), encoding="utf-8")
    address = read("https://github.com/someone/talks/blob/main/talk/b.ipynb")
    seen = repositories._see(Looked(address, place, "0" * 40), None)
    assert (seen["folder"], seen["agent"]["entry"], seen["problem"]) == ("talk/b.ipynb", "agent:b", None), seen
    with pytest.raises(FileProblem, match="no notebook"):
        repositories._see(Looked(address, place, "0" * 40), "talk/c.ipynb")


@pytest.mark.parametrize("text, said", [
    ("", "not a notebook"), ("{broken", "not a notebook"), ("[]", "not a notebook"), ('{"cells": [1]}', "not a notebook"), ("[" * 100_000, "not a notebook"),
    ('{"cells": []}', "has no code"), (notebook("x <- 1", metadata={"kernelspec": {"language": "R"}}), "not written in Python"),
    (notebook("x = 1"), "no agent that agent-dock knows"), (" " * (21 * 1024 * 1024), "larger than 20 MB"),
])
def test_a_notebook_that_makes_no_agent(tmp_path, text, said):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    target.mkdir()
    (source / "a.ipynb").write_text(text, encoding="utf-8")
    with pytest.raises(FileProblem, match=said):
        bring(source, target, "a", "A")
    assert not list(target.glob("*.py"))
