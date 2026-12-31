"""Repairs that need no coding agent."""

import asyncio
import json
import tomllib
from types import SimpleNamespace

import pytest

from dock import quick
from dock.edit import Project
from dock.helper import Helper
from dock.mending import Job, Mender
from dock.quick import choice, fix, loosened
from test_mending import asked, ended, new, press, state  # noqa: F401
from test_connect import TALK


def make_project(tmp_path, files):
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    return Project(tmp_path)


def after(folder, problem, packages=("rich",), more="", files=None, has=()):
    """What was done, and the packages after it."""
    for path, text in {"pyproject.toml": f'[project]\nname = "x"\nversion = "1"\ndependencies = {json.dumps(list(packages))}\n{more}', "agent.yaml": "name: X\nenv: [A_KEY]\n", **(files or {})}.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")
    project = Project(folder)
    done = fix(project, problem, lambda name: name in has)
    return done, tomllib.loads(project.read("pyproject.toml")), project.new


@pytest.mark.parametrize("module, package", [("structlog", "structlog"), ("git", "gitpython"), ("google.genai", "google-genai"), ("mypy_extensions", "mypy-extensions"), ("yaml.nodes", "pyyaml")])
def test_a_package_that_is_not_listed(tmp_path, module, package):
    assert after(tmp_path, f"No module named '{module}'")[1]["project"]["dependencies"] == [package, "rich"]


def test_only_what_is_known_and_missing_is_added(tmp_path):
    assert after(tmp_path / "a", "No module named 'nobody_knows_this'")[0] is None  # its name could be anybody's
    assert after(tmp_path / "b", "No module named 'rich'")[0] is None
    assert after(tmp_path / "c", "No module named 'config'", files={"app/config.py": ""})[0] is None
    assert after(tmp_path / "g", "No module named 'config'")[0] is None  # there is such a package, and it is not what the code means
    assert after(tmp_path / "d", "Please run pip install nobody-knows-this")[0] is None
    assert after(tmp_path / "f", "No module named 'google.cloud'", files={"a.py": "from google.cloud import storage\n"})[1]["project"]["dependencies"][0] == "google-cloud-storage"
    extra = '[project.optional-dependencies]\ngit = ["gitpython<4"]\n'
    assert after(tmp_path / "e", "No module named 'git'", more=extra)[1]["project"]["dependencies"] == ["gitpython<4", "rich"]


def test_an_extra_that_the_framework_asks_for(tmp_path):
    asked = 'Please install `google-genai`, you can use the `google` optional group — `pip install "pydantic-ai-slim[google]"`'
    assert after(tmp_path / "a", asked, ["pydantic-ai-slim[openai]>=1.22"])[1]["project"]["dependencies"] == ["pydantic-ai-slim[google]", "pydantic-ai-slim[openai]>=1.22"]
    lifted = '[tool.uv]\noverride-dependencies = ["crewai[tools]>=1.14"]\n'
    found = after(tmp_path / "b", 'not available, to install: uv add "crewai[anthropic]"', ["crewai[tools]<1.0"], lifted)[1]
    assert found["tool"]["uv"]["override-dependencies"] == ["crewai[anthropic,tools]>=1.14"] and found["project"]["dependencies"] == ["crewai[tools]<1.0"]


def test_versions_that_do_not_go_together(tmp_path):
    said = "No solution found when resolving dependencies: Because gradio==5.4.0 depends on pillow>=8.0,<12.0 and your project depends on pillow==12.0.0, we can conclude"
    done, about, _ = after(tmp_path, said, ["gradio==5.4.0", "pillow==12.0.0", "crewai[tools]==1.0"])
    assert about["project"]["dependencies"] == ["gradio>=5.4.0", "pillow>=12.0.0", "crewai[tools]==1.0"] and done == "Lets gradio, pillow be newer"
    assert [loosened(one) for one in ("a[b]>=1,<2; python_version<'4'", "a~=0.3", "a==1.*", "a>=1", "a")] == ["a[b]>=1; python_version<'4'", "a>=0.3", "a>=1", "a>=1", "a"]


def test_values_the_code_asks_for(tmp_path):
    done, _, new_files = after(tmp_path / "a", "Failed to load. Ensure ACCOUNT_ID and API_TOKEN are configured")
    assert done == "Asks for ACCOUNT_ID, API_TOKEN" and "env: [A_KEY, ACCOUNT_ID, API_TOKEN]" in new_files["agent.yaml"]
    assert after(tmp_path / "b", "SHOP_KEY must be set", has=("SHOP_KEY",))[0] is None  # it would get it unseen


def test_set_up_repairs_what_it_can_and_a_person_saves_it(new):  # noqa: F811
    code = "import os\nif len(os.getenv('SIGN_SECRET', '')) < 32:\n    raise RuntimeError('SIGN_SECRET must be at least 32 characters long')\n" + TALK
    dock, folder, place = new(code)
    press(dock, repair=False)
    done = ended(dock)
    assert (done["end"], done["did"], done["files"], done["cost"], done["left"]) == ("repaired", ["Asks for SIGN_SECRET"], ["agent.yaml"], None, ["SIGN_SECRET"]), done
    assert "SIGN_SECRET" not in (folder / "agent.yaml").read_text(encoding="utf-8") and state(dock) == "new" and not (place / "asked").exists()


@pytest.mark.parametrize("keep", [False, True])
def test_what_did_not_help_stays_only_for_the_coding_agent(tmp_path, keep):
    files = {"agent.yaml": "name: X\nframework: python\nentry: agent:run\n", "pyproject.toml": '[project]\nname = "x"\nversion = "1"\ndependencies = ["rich"]\n', "agent.py": ""}
    for path, text in files.items():
        (tmp_path / path).write_text(text, encoding="utf-8")
    said = iter(["No module named 'git'", "No module named 'nobody_knows_this'"])

    async def check(agent, whole):
        return {"ok": False, "problem": next(said)}

    async def change(work, *args):
        return work(*args)

    helper = SimpleNamespace(busy=lambda agent: False, renew=lambda agent: None, changes=lambda agent: {"changes": []}, copy_of=lambda agent: tmp_path, check=check)
    helper.restore = lambda agent, kept: Helper.restore(helper, agent, kept)
    agent, job = SimpleNamespace(kind=SimpleNamespace(code=True), value_of=lambda name: ""), Job()
    found = asyncio.run(Mender(None, helper, None, change)._quick(job, agent, {"ok": False, "problem": "No module named 'structlog'"}, keep))
    assert (job.did, job.fixing, found["problem"]) == (["Added the package structlog", "Added the package gitpython"], False, "No module named 'nobody_knows_this'")
    packages = tomllib.loads((tmp_path / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    assert packages == (["gitpython", "structlog", "rich"] if keep else ["rich"])


def test_a_package_is_installed_and_the_copy_loads(new):  # noqa: F811
    """Also when no coding agent was ever asked, so nothing of it is there."""
    dock, folder, _ = new("import mypy_extensions\ndef run(message, context):\n    return message\n", extra="framework: python\n")
    (folder / "agent.yaml").write_text("name: Talk\nframework: python\nentry: graph:run\n", encoding="utf-8")
    (folder / "pyproject.toml").write_text('[project]\nname = "talk"\nversion = "1"\nrequires-python = ">=3.12"\ndependencies = []\n', encoding="utf-8")
    press(dock, repair=False)
    done = ended(dock)
    assert (done["end"], done["did"], done["files"], done["left"]) == ("repaired", ["Added the package mypy-extensions"], ["pyproject.toml"], []), done


def test_a_person_says_which_field_the_message_goes_in(new):  # noqa: F811
    assert choice("The crew has several placeholders: idea, title. Set input in agent.yaml to the one the message goes in") == {"setting": "input", "fields": ["idea", "title"]}
    state_of_it = "from typing import TypedDict\nfrom langgraph.graph import StateGraph\nclass State(TypedDict):\n    company: str\n    place: str\n"
    dock, _, _ = new(state_of_it + "builder = StateGraph(State)\nbuilder.add_node('work', lambda state: {'place': 'x'})\nbuilder.add_edge('__start__', 'work')\n")
    press(dock, repair=False)
    done = ended(dock)
    assert (done["end"], done["choice"]) == ("failed", {"setting": "input", "fields": ["company", "place"]}), done
    version = dock.http.get("/agents/talk/files/agent.yaml").json()["version"]
    assert dock.http.put("/agents/talk/settings", json={"version": version, "values": {"input": "company"}}).status_code == 200
    press(dock, repair=False)
    done = ended(dock)
    assert (done["end"], done["choice"]) == ("failed", {"setting": "output", "fields": ["company", "place"]}), done


def test_coding_agent_is_told_what_free_repairs_already_tried(new):  # noqa: F811
    code = "import os\nif not os.getenv('SIGN_SECRET'):\n    raise RuntimeError('SIGN_SECRET must be set')\nimport nothing_like_this\n"
    dock, _, place = new(code, script=[f"write graph.py {TALK}"])
    press(dock, repair=True)
    done = ended(dock)
    assert done["end"] == "repaired" and done["did"] == ["Asks for SIGN_SECRET"], done
    [prompt] = asked(place)
    assert "Already repaired without a coding agent" in prompt and "Asks for SIGN_SECRET" in prompt and "nothing_like_this" in prompt


def test_quick_maps_google_cloud_submodules(tmp_path):
    proj = make_project(tmp_path, {"pyproject.toml": '[project]\nname="a"\nversion="0.1"\ndependencies=[]\n'})
    done = quick.fix(proj, "No module named 'google.cloud.bigquery'", lambda _: False)
    assert done and "google-cloud-bigquery" in proj.read("pyproject.toml")
    proj2 = make_project(tmp_path / "b", {"pyproject.toml": '[project]\nname="b"\nversion="0.1"\ndependencies=[]\n'})
    assert quick.fix(proj2, "No module named 'google.cloud.secretmanager'", lambda _: False)
    assert "google-cloud-secret-manager" in proj2.read("pyproject.toml")
    assert quick._gcp_package("google.cloud.pubsub_v1") == "google-cloud-pubsub"


def test_quick_relaxes_unresolvable_pip_freeze(tmp_path):
    proj = make_project(tmp_path, {
        "agent.py": "import httpx\n",
        "requirements.txt": "httpx==0.1.0\nold-broken-transitive==9.9.9\nanother-pin==1.2.3\n",
    })
    done = quick.fix(proj, quick.CLASHES + ": old-broken-transitive==9.9.9", lambda _: False)
    assert done
    deps = proj.read("requirements.txt")
    assert "httpx" in deps and "old-broken-transitive" not in deps
    # <= 60% pinned is left untouched
    proj2 = make_project(tmp_path / "b", {
        "agent.py": "import httpx\n",
        "requirements.txt": "httpx\nrich\nold-broken-transitive==9.9.9\n",
    })
    assert quick.fix(proj2, quick.CLASHES + ": old-broken-transitive==9.9.9", lambda _: False) is None
    # pyproject.toml generated from pip freeze (>60% == pins) is relaxed to unpinned AST imports
    proj3 = make_project(tmp_path / "c", {
        "agent.py": "import httpx\n",
        "pyproject.toml": '[project]\nname = "c"\nversion = "0.1"\ndependencies = [\n  "httpx==0.1.0",\n  "old-broken-transitive==9.9.9",\n  "another-pin==1.2.3",\n]\n',
    })
    done3 = quick.fix(proj3, quick.CLASHES + ": old-broken-transitive==9.9.9", lambda _: False)
    assert done3 and "pyproject.toml" in done3
    assert quick.listed(proj3) == ["httpx"]


def test_quick_wraps_class_entry_without_llm(tmp_path):
    proj = make_project(tmp_path, {
        "agent.yaml": "name: a\nframework: langgraph\nentry: app:MyAgent\n",
        "app.py": "class MyAgent:\n    def __init__(self):\n        pass\n    def invoke(self, x):\n        return x\n",
    })
    done = quick.fix(proj, "app:MyAgent is a class, not a runnable agent", lambda _: False)
    assert done and "dock_entry:agent" in proj.read("agent.yaml")
    assert "MyAgent()" in (proj.read("dock_entry.py") or "")

    # Zero-arg factory function
    proj_fn = make_project(tmp_path / "fn", {
        "agent.yaml": "name: a\nframework: langgraph\nentry: app:build_agent\n",
        "app.py": "def build_agent(mode='fast'):\n    return object()\n",
    })
    assert quick.fix(proj_fn, "app:build_agent is a function, not a runnable agent", lambda _: False)
    assert "dock_entry:agent" in proj_fn.read("agent.yaml") and "build_agent()" in (proj_fn.read("dock_entry.py") or "")

    # @dataclass with defaults
    proj_dc = make_project(tmp_path / "dc", {
        "agent.yaml": "name: a\nframework: langgraph\nentry: app:CfgAgent\n",
        "app.py": "from dataclasses import dataclass\n@dataclass\nclass CfgAgent:\n    name: str = 'x'\n",
    })
    assert quick.fix(proj_dc, "app:CfgAgent is a class, not a runnable agent", lambda _: False)
    assert "CfgAgent()" in (proj_dc.read("dock_entry.py") or "")

    # Required args -> not wrapped
    proj_req = make_project(tmp_path / "req", {
        "agent.yaml": "name: a\nframework: langgraph\nentry: app:NeedArg\n",
        "app.py": "class NeedArg:\n    def __init__(self, key):\n        self.key = key\n",
    })
    assert quick.fix(proj_req, "app:NeedArg is a class, not a runnable agent", lambda _: False) is None


@pytest.mark.parametrize("framework, err", [
    ("langgraph", "entry 'app:MyAgent' must be a StateGraph, or a function that gives one"),
    ("crewai", "entry must be a Crew, a function that returns one, or a class with a crew method"),
    ("pydantic-ai", "entry 'app:MyAgent' must be a Pydantic AI Agent, or a function that returns one"),
    ("openai-agents", "entry 'app:MyAgent' must be an Agent of the OpenAI Agents SDK, or a function that returns one"),
])
def test_quick_wraps_real_worker_entry_errors(tmp_path, framework, err):
    proj = make_project(tmp_path, {
        "agent.yaml": f"name: a\nframework: {framework}\nentry: app:MyAgent\n",
        "app.py": "class MyAgent:\n    pass\n",
    })
    done = quick.fix(proj, err, lambda _: False)
    assert done and "dock_entry:agent" in proj.read("agent.yaml")
    assert "MyAgent()" in (proj.read("dock_entry.py") or "")


def test_quick_wrap_entry_guards_and_python_skip(tmp_path):
    # python framework is skipped
    proj_py = make_project(tmp_path / "py", {
        "agent.yaml": "name: a\nframework: python\nentry: app:MyAgent\n",
        "app.py": "class MyAgent:\n    pass\n",
    })
    assert quick.fix(proj_py, "entry 'app:MyAgent' must be a function", lambda _: False) is None

    # invalid identifier is rejected
    proj_bad = make_project(tmp_path / "bad", {
        "agent.yaml": "name: a\nframework: langgraph\nentry: app:bad-name\n",
        "app.py": "class MyAgent:\n    pass\n",
    })
    assert quick.fix(proj_bad, "entry 'app:bad-name' must be a StateGraph, or a function that gives one", lambda _: False) is None

    # existing dock_entry.py is not overwritten
    proj_exist = make_project(tmp_path / "exist", {
        "agent.yaml": "name: a\nframework: langgraph\nentry: app:MyAgent\n",
        "app.py": "class MyAgent:\n    pass\n",
        "dock_entry.py": "# keep me\n",
    })
    done = quick.fix(proj_exist, "entry 'app:MyAgent' must be a StateGraph, or a function that gives one", lambda _: False)
    assert done and "dock_entry_1.py" in done
    assert proj_exist.read("dock_entry.py") == "# keep me\n"
    assert "MyAgent()" in (proj_exist.read("dock_entry_1.py") or "")
    assert "dock_entry_1:agent" in proj_exist.read("agent.yaml")
