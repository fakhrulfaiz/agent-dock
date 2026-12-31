"""Code from elsewhere, in the shapes that people really publish."""

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from dock import files
from dock.bring import at_least, fields_of, may_need, packages, recognise
from dock.edit import Project
from helpers import reply_of, said, write_agent
from test_connect import TALK

COMPILED = "from langgraph.graph import StateGraph\n\ngraph = StateGraph(dict).add_node(len).add_edge('a', 'b').compile(name='x')\n"


def put(folder, given):
    for path, text in given.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")
    return Project(folder)


def seen(folder, given):
    return recognise(put(folder, given))[:2]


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
    ({"02_main.py": f"{SDK}one = Agent(name='a')\ntwo = Agent(name='b')\ndef answer(question: str):\n    Runner.run_sync(one, question)\n    Runner.run_sync(two, question)\n"}, ("openai-agents", "02_main:two")),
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
    assert made(None, poetry("^3.10")) == (">=3.12,<3.13", None) and made(None, poetry("^3.13")) == (">=3.13,<3.14", None)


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


def test_our_framework_fits_what_the_project_needs(tmp_path):
    """An exact version of ours next to theirs could not be installed."""
    least, ours = ("pydantic-ai-slim>=1.22",), ("pydantic-ai-slim[openai]==2.83.0",)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1"\ndependencies = ["pydantic-ai==1.22.0"]\n', encoding="utf-8")
    project = Project(tmp_path)
    packages(project, "shop", ours, least=least)
    assert tomllib.loads(project.new["pyproject.toml"])["project"]["dependencies"] == ["pydantic-ai-slim[openai]>=1.22,<=2.83.0", "pydantic-ai==1.22.0"]
    (bare := tmp_path / "bare").mkdir()
    project = Project(bare)
    packages(project, "shop", ours, least=least)
    assert tomllib.loads(project.new["pyproject.toml"])["project"]["dependencies"] == list(ours)
    project = put(tmp_path / "parts", {"python/pyproject.toml": '[project]\nname = "x"\nversion = "1"\nrequires-python = ">=3.13"\ndependencies = ["rich"]\n', "python/app/agent.py": ""})
    packages(project, "shop", ours, least=least, module="python.app.agent")
    about = tomllib.loads(project.new["pyproject.toml"])["project"]
    assert (about["dependencies"], about["requires-python"]) == (["rich", "pydantic-ai-slim[openai]>=1.22,<=2.83.0"], ">=3.13,<3.14")


def test_agents_and_keys_that_are_easy_to_overlook(tmp_path):
    own = "from google.adk.agents import BaseAgent\nclass Bot(BaseAgent):\n    pass\nroot_agent = Bot(name='bot')\n"
    assert seen(tmp_path / "a", {"app/agent.py": own}) == ("adk", "app.agent:root_agent")
    model = "import os\nfrom google.adk.agents import Agent\nroot_agent = Agent(name='a', model=os.environ.get('BIG_MODEL'))\n"
    assert recognise(put(tmp_path / "b", {"agent.py": model}))[2] == ["BIG_MODEL"]
    one, more = "from pydantic_ai import Agent\nagent = Agent('openai:gpt-5.6')\n", "OTHERS = ['anthropic:claude-sonnet-5-6']\n"
    assert recognise(put(tmp_path / "c", {"agent.py": one}))[2] == ["OPENAI_API_KEY"]
    assert recognise(put(tmp_path / "d", {"agent.py": one, "models.py": more}))[2] == []  # a list to choose from
    sets = "import os\nos.environ['MODE'] = 'x'\nos.environ['A_KEY'] = os.environ['A_KEY']\nprint(os.environ['MODE'], os.environ['PLACE'])\n"
    assert recognise(put(tmp_path / "e", {"agent.py": sets}))[2] == ["A_KEY", "PLACE"]


def test_code_that_names_files_of_its_own_folder(tmp_path):
    """As it works for a person who starts it in that folder."""
    put(tmp_path, {"app/crew.py": "from tools.one import ONE\nimport helper\nimport json\nRESULT = (ONE, helper.NAME, json.__name__)\n", "app/tools/one.py": "ONE = 1\n",
                   "app/helper.py": "NAME = 'app'\n", "web/helper.py": "NAME = 'web'\n", "web/json.py": "raise SystemExit\n"})
    worker = Path(files.__file__).parent / "worker"
    code = f"import sys; sys.path[:0] = [{str(worker)!r}, {str(tmp_path)!r}]; import _dock_folders; _dock_folders.use({str(tmp_path)!r}); from app.crew import RESULT; print(RESULT)\ntry:\n    import nowhere\nexcept ImportError as e:\n    print(e)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.stdout.splitlines() == ["(1, 'app', 'json')", "No module named 'nowhere'"], done.stderr


def test_a_framework_that_is_too_old_for_us(tmp_path):
    def after(folder, asked):
        project = put(tmp_path / folder, {"pyproject.toml": f'[project]\nname = "x"\nversion = "1"\ndependencies = [{json.dumps(asked)}]\n'})
        return at_least(project, ("crewai>=1.14",)), tomllib.loads(project.read("pyproject.toml"))["tool"]["uv"]

    assert after("a", "crewai[tools]>=0.119.0,<1.0.0") == (["crewai[tools]>=0.119.0,<1.0.0"], {"override-dependencies": ["crewai[tools]>=1.14"]})
    for n, fits in enumerate(("crewai==1.15.2", "crewai>=0.80", "crewai", "crewai~=1.2", "crewai<1.16", "crewai==1.15.*")):
        assert after(f"b{n}", fits) == ([], {"constraint-dependencies": ["crewai>=1.14"]}), fits


def test_a_list_that_conda_made(tmp_path):
    project = put(tmp_path, {"requirements.txt": "anyio @ file:///home/conda/work/anyio_1/dist\nrich==14.0\n"})
    packages(project, "shop", ("langgraph==1.3.5",))
    assert tomllib.loads(project.new["pyproject.toml"])["project"]["dependencies"] == ["anyio", "rich==14.0", "langgraph==1.3.5"]


def test_code_without_an_agent_says_so(server, tmp_path):
    write_agent(tmp_path / "agents", "none", "x = 1\n")
    about = tmp_path / "agents/none/agent.yaml"
    about.write_text(about.read_text(encoding="utf-8").replace("graph:builder", "other:build"), encoding="utf-8")
    assert "entry 'other:build' names other.py, which is not there" in said(server().send("none", "c", "hi"))


def test_the_fields_of_a_crew(tmp_path):
    tasks = "look:\n  description: 'Look at {company} in {year}. Answer as {\"a\": 1}'\n  agent: one\n"
    project = put(tmp_path / "a", {"src/shop/crew.py": "", "src/shop/config/tasks.yaml": tasks, "src/shop/config/agents.yaml": "one:\n  goal: Know {company}\n"})
    assert fields_of(project, "src.shop.crew:Shop") == {"company": "text", "year": "text"}
    assert fields_of(put(tmp_path / "b", {"crew.py": "", "config/tasks.yaml": "look:\n  description: Look at {company}\n"}), "crew:Shop") is None


def test_code_that_imports_its_own_folder_by_name(tmp_path):
    from dock.bring import bring

    source, target = tmp_path / "campaign", tmp_path / "other"
    put(source, {"agent.py": "from campaign.words import HELLO\nfrom pydantic_ai import Agent\n\nagent = Agent('openai:gpt-5', instructions=HELLO)\n", "words.py": "HELLO = 'hi'\n"})
    target.mkdir()
    bring(source, target, "other", "Other")
    ran = subprocess.run([sys.executable, "-c", "from campaign.words import HELLO; print(HELLO)"], cwd=target, capture_output=True, text=True)
    assert ran.stdout.strip() == "hi", ran.stderr


def test_a_graph_gets_the_settings_its_class_has_by_itself(server, tmp_path, chat_environment):
    code = """from dataclasses import dataclass
from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime

@dataclass
class Context:
    word: str = "by itself"

def answer(state: dict, runtime: Runtime[Context]):
    return {"text": runtime.context.word}

builder = StateGraph(State, context_schema=Context).add_node("answer", answer).add_edge(START, "answer")
"""
    code = "from typing import TypedDict\n\nclass State(TypedDict):\n    text: str\n\n" + code
    write_agent(tmp_path / "agents", "settled", code)
    assert reply_of(server({}).send("settled", "c1", "hi")) == "by itself"


def test_candidate_folders_finds_agents_and_skips_symlinks(tmp_path):
    from dock import bring

    root = tmp_path / "repo"
    (root / "examples" / "bot").mkdir(parents=True)
    (root / "examples" / "bot" / "langgraph.json").write_text("{}", encoding="utf-8")
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "node_modules" / "pkg" / "package.json").write_text("{}", encoding="utf-8")
    (root / "dist" / "out").mkdir(parents=True)
    (root / "dist" / "out" / "pyproject.toml").write_text("", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "agent.yaml").write_text("name: bad\n", encoding="utf-8")
    (root / "link").symlink_to(outside)
    found = bring.candidate_folders(root)
    assert [f["path"] for f in found] == ["examples/bot"]
    assert found[0]["hint"] == "langgraph.json"


def test_bring_max_files_raises_with_candidate_folders(tmp_path):
    from dock import bring
    from dock.files import FileProblem

    (tmp_path / "examples" / "bot").mkdir(parents=True)
    (tmp_path / "examples" / "bot" / "langgraph.json").write_text("{}", encoding="utf-8")
    for i in range(files.MAX_FILES):
        (tmp_path / f"f{i}.txt").write_text("x", encoding="utf-8")
    target = tmp_path / "out"
    target.mkdir()
    with pytest.raises(FileProblem) as exc:
        bring.bring(tmp_path, target, "bot", "Bot")
    assert exc.value.more["folders"] == [{"path": "examples/bot", "hint": "langgraph.json"}]


def test_repositories_see_max_files_returns_candidate_folders(tmp_path):
    from dock.repositories import Address, Looked, Repositories

    repos = Repositories(tmp_path / "repos")
    place = repos.place / "tok"
    code = place / "code"
    (code / "examples" / "research").mkdir(parents=True)
    (code / "examples" / "research" / "langgraph.json").write_text("{}", encoding="utf-8")
    (code / "pyproject.toml").write_text('[project]\nname = "big"\nversion = "0.1.0"\n', encoding="utf-8")
    for i in range(files.MAX_FILES):
        (code / f"f{i}.txt").write_text("x", encoding="utf-8")
    one = Looked(Address("https://example.com/org/big"), place, "abc1234")
    result = repos._see(one, None)
    assert result["agent"] is None
    assert result["folders"] == [{"path": "examples/research", "hint": "langgraph.json"}]
    assert str(files.MAX_FILES) in result["problem"]


def test_settings_keys_finds_pydantic_base_settings_fields():
    import ast

    from dock import bring

    code = """
from pydantic_settings import BaseSettings
class Config(BaseSettings):
    OPENAI_API_KEY: str
    search_token: str = Field(alias="TAVILY_API_KEY")
    debug: bool = False
"""
    keys = bring.settings_keys(ast.parse(code))
    assert "OPENAI_API_KEY" in keys and "TAVILY_API_KEY" in keys and "debug" not in keys


def test_settings_keys_merged_into_recognised_env(tmp_path):
    code = """
from pydantic_settings import BaseSettings
from pydantic import Field

class Settings(BaseSettings):
    OPENAI_API_KEY: str
    search_token: str = Field(alias="TAVILY_API_KEY")
    debug: bool = False

def run(message, context):
    return message
"""
    _, _, env, ok = recognise(put(tmp_path, {"agent.py": code}))
    assert ok
    assert "OPENAI_API_KEY" in env and "TAVILY_API_KEY" in env and "debug" not in env


def test_stand_in_secret_is_48_chars():
    from dock import process, variables

    assert len(process.STAND_IN_SECRET) == 48
    assert process.STAND_IN_SECRET == "sk-dock-standin-" + "0" * 32
    assert variables.stand_in("TOKEN_TIMEOUT") == "1"
    assert variables.stand_in("KEY_SIZE") == "1"
    assert variables.stand_in("SECRET_PORT") == "1"
    assert variables.stand_in("AUTH_URL") == "http://127.0.0.1:1"
    assert variables.stand_in("MY_API_KEY") == process.STAND_IN_SECRET


def test_bring_handles_folder_with_spaces(tmp_path):
    from dock import bring

    src = tmp_path / "my agent folder"
    src.mkdir()
    (src / "agent.py").write_text("def run(message, context):\n    return message\n", encoding="utf-8")
    dst = tmp_path / "agents" / "my-agent"
    dst.mkdir(parents=True)
    bring.bring(src, dst, "my-agent", "My Agent")
    assert (dst / "agent.yaml").is_file()
