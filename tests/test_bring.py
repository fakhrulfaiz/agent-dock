"""Code from elsewhere, in the shapes that people really publish."""

import tomllib

import pytest

from dock.bring import at_least, may_need, packages, recognise
from dock.edit import Project
from helpers import reply_of, said, write_agent
from test_connect import TALK

COMPILED = "from langgraph.graph import StateGraph\n\ngraph = StateGraph(dict).add_node(len).add_edge('a', 'b').compile(name='x')\n"


def seen(folder, files):
    for path, text in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")
    return recognise(Project(folder))[:2]


LG = "from langgraph.graph import StateGraph\n"
WORKERS = {"agents/__init__.py": "", "agents/writer.py": f"{LG}builder = StateGraph(dict)\ngraph = builder.compile()\n", "agents/zeta.py": f"{LG}builder = StateGraph(dict)\ngraph = builder.compile()\n"}
BOTH = "from agents.writer import graph as writer\nfrom agents.zeta import graph as zeta\n"
PY = "from pydantic_ai import Agent\n"
SDK = "from agents import Agent, Runner\n"


@pytest.mark.parametrize("files, found", [
    # A node that is a whole agent, and one whose function calls an agent.
    ({**WORKERS, "team/lead.py": f"{LG}{BOTH}lead = StateGraph(dict)\nlead.add_node('writer', writer)\nlead.add_node('zeta', zeta)\n"}, ("langgraph", "team.lead:lead")),
    ({**WORKERS, "a/lead.py": f"{LG}{BOTH}def write(state):\n    return writer.invoke(state)\nlead = StateGraph(dict)\nlead.add_node(write)\n"}, ("langgraph", "a.lead:lead")),
    # Made by functions, one in the other, and passed on by __init__.py.
    ({"src/team/__init__.py": "from .helper import make_helper\n", "src/team/helper.py": "from langchain.agents import create_agent\ndef make_helper():\n    return create_agent('m')\n",
      "src/build.py": f"{LG}from src.team import make_helper\ndef build():\n    g = StateGraph(dict)\n    g.add_node('h', make_helper())\n    return g\n"}, ("langgraph", "src.build:build")),
    # langgraph.json names the workers first.
    ({**WORKERS, "langgraph.json": '{"graphs": {"w": "./agents/writer.py:graph", "z": "./agents/zeta.py:graph", "t": "./lead.py:team"}}',
      "lead.py": f"{LG}{BOTH}lead = StateGraph(dict)\nlead.add_node('writer', writer)\nteam = lead.compile()\n"}, ("langgraph", "lead:lead")),
    # The first of langgraph.json stays when the one that uses others has nothing to do with it.
    ({**WORKERS, "main.py": f"{LG}graph = StateGraph(dict).compile()\n", "langgraph.json": '{"graphs": {"main": "./main.py:graph", "z": "./agents/zeta.py:graph", "t": "./lead.py:lead"}}',
      "lead.py": f"{LG}{BOTH}lead = StateGraph(dict)\nlead.add_node('zeta', zeta)\n"}, ("langgraph", "main:graph")),
    # Called in a tool, handed over to, and handed over to each other.
    ({"main.py": f"{PY}boss = Agent('m')\nhelper = Agent('m')\n@boss.tool\ndef look(ctx):\n    return helper.run_sync('x')\n"}, ("pydantic-ai", "main:boss")),
    ({"main.py": f"{SDK}triage = Agent(name='t', handoffs=[])\nsales = Agent(name='s', handoffs=[triage])\nfaq = Agent(name='f', handoffs=[triage])\ntriage.handoffs = [sales, faq]\n"}, ("openai-agents", "main:triage")),
    # Plain Python has them work in turn: then its function is the agent.
    ({"main.py": f"{SDK}one = Agent(name='a')\ntwo = Agent(name='b')\nasync def answer(question: str):\n    x = await Runner.run(one, question)\n    return await Runner.run(two, x)\ndef main():\n    answer(input())\n"}, ("python", "dock_team:run")),
    ({"main.py": f"{SDK}one = Agent(name='a')\ntwo = Agent(name='b')\ndef answer(name, age):\n    Runner.run_sync(one, name)\n    Runner.run_sync(two, age)\n"}, ("openai-agents", "main:two")),
    ({"graph.py": COMPILED}, ("langgraph", "graph:graph")),
    ({"main.py": "from langchain.agents import create_agent\nagent = create_agent('openai:gpt', tools=[])\n"}, ("langgraph", "main:agent")),
    ({"main.py": "from langgraph.prebuilt import create_react_agent\nagent = create_react_agent('openai:gpt', [])\n"}, ("langgraph", "main:agent")),
    ({"base.py": "from abc import ABC, abstractmethod\nfrom langchain.agents import create_agent\nclass Base(ABC):\n    def make(self):\n        return create_agent('openai:gpt')\n    @abstractmethod\n    def prompt(self): ...\n",
      "parts/flow.py": COMPILED}, ("langgraph", "parts.flow:graph")),
    ({"main.py": "from agents import Agent\nhelper = Agent[dict](name='helper')\n"}, ("openai-agents", "main:helper")),
    # What LangGraph's own server would run, and not the example beside it.
    ({"langgraph.json": '{"graphs": {"agent": "./src/app/graph.py:app"}}', "src/app/graph.py": "from app.parts import make\napp = make()\n", "a.py": COMPILED}, ("langgraph", "src.app.graph:app")),
    ({"langgraph.json": '{"graphs": {"agent": {"path": "./g.py:graph"}}}', "g.py": TALK + "\ngraph = builder.compile()\nother = StateGraph(State)\n"}, ("langgraph", "g:builder")),
    ({"langgraph.json": '{"graphs": {"agent": "./g.py:graph"}}', "g.py": TALK + "\ngraph = builder.compile(interrupt_before=['work'])\n"}, ("langgraph", "g:graph")),
    ({"crew.py": "from crewai import Crew\n@CrewBase\nclass Shop:\n    @crew\n    def crew(self):\n        return Crew(tasks=[])\n"}, ("crewai", "crew:Shop")),
    ({"langgraph.json": "[broken", "graph.py": COMPILED}, ("langgraph", "graph:graph")),
])
def test_what_public_code_is(tmp_path, files, found):
    assert seen(tmp_path, files) == found


def test_packages_of_a_poetry_project(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.poetry]\nname = "x"\n[tool.poetry.dependencies]\npython = ">=3.10,<3.13"\ncrewai = {extras = ["tools"], version = "^0.51.1"}\nhttpx = "~1.2"\n'
        'rich = "*"\nplain = "1.2.3"\nbig = "^2.1"\nmine = {path = "../mine"}\n[build-system]\nrequires = ["poetry-core"]\n', encoding="utf-8")
    project = Project(tmp_path)
    packages(project, "shop", ("crewai==9.0.0", "extra==1.0"))
    about = tomllib.loads(project.new["pyproject.toml"])
    assert about["project"]["dependencies"] == ["crewai[tools]>=0.51.1,<0.52.0", "httpx>=1.2,<1.3", "rich", "plain==1.2.3", "big>=2.1,<3.0", "extra==1.0"]
    assert "build-system" not in about and about["tool"]["uv"]["package"] is False


def test_the_python_a_project_names(tmp_path):
    def made(named: str | None, files: dict[str, str]) -> tuple[str, str | None]:
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        root.mkdir()
        for path, text in ({".python-version": named} | files if named else files).items():
            (root / path).write_text(text, encoding="utf-8")
        project = Project(root)
        packages(project, "shop", ("extra==1.0",))
        return tomllib.loads(project.new["pyproject.toml"])["project"]["requires-python"], project.new.get(".python-version")

    own = {"pyproject.toml": '[project]\nname = "x"\nversion = "1"\nrequires-python = ">=3.10"\ndependencies = []\n'}
    poetry = lambda python: {"pyproject.toml": f'[tool.poetry]\nname = "x"\n[tool.poetry.dependencies]\npython = "{python}"\n'}  # noqa: E731
    assert made("3.13.2\n", own) == (">=3.13,<3.14", None) and made("3.14", {"requirements.txt": "rich"}) == (">=3.14,<3.15", None)
    assert made("3.11", own) == (">=3.12,<3.13", "3.12\n")  # uv refuses a project whose two files do not agree
    assert made(None, poetry("^3.10")) == (">=3.12,<3.13", None) and made(None, poetry("^3.13")) == (">=3.13,<4.0", None)


@pytest.mark.parametrize("wanted, python", [
    ('requires-python = ">=3.10"\n', ">=3.12,<3.13"),  # uv looks for packages for each Python it names, and ours are not for all
    ("requires-python = '>=3.9, <4.0'\n", ">=3.12,<3.13"),
    ("", ">=3.12,<3.13"),
    ('requires-python = ">=3.10,<3.12"\n', ">=3.10,<3.12"),  # it says that it does not work with ours
    ('requires-python = "==3.12.*"\n', "==3.12.*"),
])
def test_the_python_of_a_project(tmp_path, wanted, python):
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "1"\n{wanted}dependencies = [\n  "rich",\n]\n\n[tool.other]\nrequires-python = ">=3.1"\n', encoding="utf-8")
    project = Project(tmp_path)
    packages(project, "shop", ("extra==1.0",))
    about = tomllib.loads(project.new["pyproject.toml"])
    assert about["project"]["requires-python"] == python and about["tool"]["other"]["requires-python"] == ">=3.1"
    assert about["project"]["dependencies"] == ["extra==1.0", "rich"]


@pytest.mark.parametrize("more", ["", "[tool.uv]\npackage = false\n", "[tool.uv]\nconstraint-dependencies = ['own>=1']\n"])
def test_a_version_too_old_for_us_is_ruled_out(tmp_path, more):
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "1"\ndependencies = ["crewai>=0.1"]\n{more}', encoding="utf-8")
    project = Project(tmp_path)
    at_least(project, ("crewai>=1.14",))
    uv = tomllib.loads(project.read("pyproject.toml"))["tool"]["uv"]
    assert uv["constraint-dependencies"] == (["own>=1"] if "own" in more else ["crewai>=1.14"]) and uv.get("package", False) is False


def test_a_pyproject_with_settings_of_tools_only(tmp_path):
    (tmp_path / "pyproject.toml").write_text("# Tools only\n[tool.ruff]\nline-length = 90\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("langgraph==1.2.12\nrich  # nice\n", encoding="utf-8")
    project = Project(tmp_path)
    packages(project, "shop", ("langgraph==9.0", "extra==1.0"))
    about = tomllib.loads(project.new["pyproject.toml"])
    assert about["project"]["dependencies"] == ["langgraph==1.2.12", "rich", "extra==1.0"] and about["tool"]["ruff"] == {"line-length": 90}


def test_keys_that_its_example_names(tmp_path):
    (tmp_path / ".env.example").write_text("# TAVILY_API_KEY=...\nOPENAI_API_KEY=sk-1\nexport A_TOKEN=\nPORT=1\nPATH=x\nOPENAI_API_KEY=2\n", encoding="utf-8")
    assert may_need(tmp_path, ["A_TOKEN"]) == ["TAVILY_API_KEY", "OPENAI_API_KEY"]
    assert may_need(tmp_path / "none", []) == []


def test_a_graph_that_is_compiled_or_made_by_a_function(server, tmp_path):
    agents, made = tmp_path / "agents", {
        "compiled": "\ngraph = builder.compile()\n",
        "function": "\ndef graph():\n    return builder.compile()\n",
        "later": "\nasync def graph(model='x'):\n    return builder\n",
        "stops": "\ngraph = builder.compile(interrupt_before=['work'])\n",
        "demo": "\ndef graph():\n    print('a demo')\n",
    }
    for name, end in made.items():
        about = write_agent(agents, name, TALK + end) / "agent.yaml"
        about.write_text(about.read_text(encoding="utf-8").replace("graph:builder", "graph:graph"), encoding="utf-8")
    dock = server()
    for name in ("compiled", "function", "later"):
        assert reply_of(dock.send(name, "c", "tea")) == "got tea", name
        assert reply_of(dock.send(name, "c", "milk")) == "got milk", name
    assert "interrupt_before" in said(dock.send("stops", "c", "tea"))
    assert "gives no graph" in said(dock.send("demo", "c", "tea"))
