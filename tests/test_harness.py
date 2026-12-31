"""A harness: its parts are files, what is off or asks first, and what it cannot reach."""

import io
import json
import os
import subprocess
import zipfile
from types import SimpleNamespace

import httpx
import pytest

from dock import fence, harness, kinds
from dock.agents import load_agent
from dock.files import FileProblem
from fake_provider import KEY, Provider
from helpers import wait_until

FORM = {"name": "Helper", "description": "", "provider": "compatible", "model": "small", "key": "MODEL_KEY", "address": "http://127.0.0.1:1", "prompt": "You help.", "tools": ["calculator"]}


@pytest.fixture
def agent(tmp_path):
    """Its files, without a service."""
    for name, text in kinds.files_for("harness", "helper", FORM).items():
        (tmp_path / "helper" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "helper" / name).write_text(text, encoding="utf-8")
    return lambda: load_agent(tmp_path, "helper")


def write(agent, path: str, text: str) -> None:
    (agent().directory / path).parent.mkdir(parents=True, exist_ok=True)
    (agent().directory / path).write_text(text, encoding="utf-8")


def test_each_part_can_be_switched(agent):
    assert agent().problem is None
    write(agent, *harness.new(agent(), "skills", "invoice", 'Use it for "bills": always'))
    write(agent, *harness.new(agent(), "subagents", "reader", "Reads long files"))
    shown = harness.parts(agent())
    by = {one["key"]: one for one in shown["parts"]}
    assert by["skills/invoice"]["about"] == 'Use it for "bills": always' and by["subagents/reader"]["about"] == "Reads long files"
    assert [by[key]["level"] for key in ("read", "change", "commands", "tools/calculator")] == ["allow", "ask", "off", "allow"]
    changes = [{"part": "skills/invoice", "on": False}, {"part": "change", "level": "off"}, {"part": "tools/calculator", "level": "ask"}]
    write(agent, harness.FILE, harness.changed(agent(), changes)[0])
    now = harness.parts(agent())
    assert {one["key"] for one in now["parts"] if not one["on"]} == {"skills/invoice", "change", "commands"} and now["tokens"] < shown["tokens"]
    assert harness.settings(agent().code)["tools"] == {"calculator": "ask"}
    assert [(one["path"], one["after"] is None) for one in harness.without(agent(), "skills/invoice")] == [("skills/invoice/SKILL.md", True), (harness.FILE, False)]


def test_a_coding_agent_can_make_one_with_a_name():
    assert "model: deepseek-flash" in kinds.files_for("harness", "a", {"id": "a", "name": "A", "description": ""})["agent.yaml"]


def test_commands_ask_without_a_fence(agent):
    with pytest.raises(FileProblem, match="fence or a sandbox"):
        harness.changed(agent(), [{"part": "commands", "level": "allow"}])
    write(agent, harness.FILE, "may: {commands: allow, read: off}\n")
    by = {one["key"]: one["level"] for one in harness.parts(agent())["parts"]}
    assert (by["commands"], by["read"]) == ("ask", "off")  # a plain off is false in YAML
    write(agent, harness.FILE, "may: {commands: always}\n")
    assert "must be allow, ask or off" in harness.parts(agent())["problem"]


def test_its_own_work_is_no_new_version(agent):
    before = agent().fingerprint()
    write(agent, "work/made.py", "x = 1\n")
    write(agent, "memory/MEMORY.md", "Tea\n")
    assert agent().fingerprint() == before
    write(agent, "skills/tea/SKILL.md", "---\nname: tea\ndescription: d\n---\n")
    assert agent().fingerprint() != before


@pytest.mark.skipif(fence.unavailable() is not None, reason="no fence can be made here")
def test_behind_a_fence_its_rules_stay(dock, tmp_path):
    """Commands need not ask there, so they must not be able to give it more."""
    folder = tmp_path / "agents/helper"
    with (folder / "agent.yaml").open("a", encoding="utf-8") as file:
        file.write(f"runs_in: fence\nnetwork: ['{dock.provider.url[7:]}']\n")
    assert dock.http.put("/agents/helper/harness", json={"changes": [{"part": "commands", "level": "allow"}]}).status_code == 200
    command = "echo 'may: {}' > ../harness.yaml; echo x > ../harness.py; touch ../tools2.py; echo Tea > ../memory/MEMORY.md; echo hi > made"
    before = {name: (folder / name).read_text(encoding="utf-8") for name in ("harness.yaml", "harness.py")}
    got = dock.http.post("/agents/helper/invoke", json={"input": f"use execute {json.dumps({'command': command})}"}, timeout=280).json()
    assert got.get("output") == "Hello there", got  # and no question
    assert (folder / "work/made").is_file() and (folder / "memory/MEMORY.md").read_text(encoding="utf-8") == "Tea\n"
    assert before == {name: (folder / name).read_text(encoding="utf-8") for name in before} and not (folder / "tools2.py").exists()


@pytest.fixture
def dock(server):
    provider = Provider()
    dock = server({"DOCK_EDIT": "1", "MODEL_KEY": KEY})
    made = dock.http.post("/agents", json={**FORM, "id": "helper", "kind": "harness", "address": provider.url})
    assert made.status_code == 200, made.text
    yield SimpleNamespace(http=dock.http, provider=provider)
    provider.close()


def test_what_it_may_do(dock, tmp_path):
    folder = tmp_path / "agents/helper"
    (folder / "work").mkdir()
    (folder / "work/list.txt").write_text("coffee", encoding="utf-8")
    say = lambda text, **more: dock.http.post("/agents/helper/invoke", json={"input": text, **more}, timeout=280).json()

    def use(name: str, answer: str | None = None, **arguments) -> tuple[str | None, str]:
        """The question, and what the tool told the model."""
        got = say(f"use {name} {json.dumps(arguments)}")
        question = got.get("question")
        if question:
            got = say(answer, conversation=got["conversation"])
        assert got.get("output") == "Hello there", got
        return question, str(dock.provider.asked[-1]["body"]["messages"][-1]["content"])

    question, told = use("read_file", file_path="/list.txt")
    assert question is None and "coffee" in told
    names = [one["function"]["name"] for one in dock.provider.asked[-1]["body"]["tools"]]
    assert {"read_file", "write_file", "task", "calculator"} <= set(names) and "execute" not in names
    question, told = use("write_file", "Allow", file_path="/new.txt", content="tea")
    assert question == "Allow write_file (file_path: /new.txt, content: tea)?" and (folder / "work/new.txt").read_text() == "tea"
    question, told = use("write_file", "not now", file_path="/other.txt", content="tea")
    assert "not now" in told and not (folder / "work/other.txt").exists()
    assert "traversal" in use("read_file", file_path="/../agent.yaml")[1]

    assert dock.http.post("/agents/helper/harness", json={"group": "skills", "name": "invoice", "about": "For bills"}).status_code == 200
    assert "For bills" in use("read_file", file_path="/skills/invoice/SKILL.md")[1] and "For bills" in str(dock.provider.asked[-1]["body"]["messages"][0])
    assert "denied" in use("write_file", "yes", file_path="/skills/invoice/SKILL.md", content="bad")[1]
    assert "denied" in use("delete", "yes", file_path="/skills")[1] and "denied" in use("delete", "yes", file_path="/memory")[1]
    use("edit_file", "yes", file_path="/memory/MEMORY.md", old_string="# What to remember", new_string="# Tea")
    assert "# Tea" in (folder / "memory/MEMORY.md").read_text(encoding="utf-8")

    assert dock.http.put("/agents/helper/harness", json={"changes": [{"part": "commands", "level": "ask"}]}).status_code == 200
    question, told = use("execute", "yes", command="set" if os.name == "nt" else "env")
    assert question and "PATH" in told and KEY not in told  # its commands get no keys

    steps = lambda: [(one["name"], one.get("about")) for one in dock.http.get(f"/agents/helper/runs/{dock.http.get('/agents/helper/runs').json()['runs'][0]['id']}").json()["steps"]]
    use("read_file", file_path="/list.txt")
    assert steps() == [("model", None), ("read_file", "/list.txt"), ("model", None)]

    # Played again with the answers it got then, without the model.
    run, asked = dock.http.get("/agents/helper/runs").json()["runs"][0]["id"], len(dock.provider.asked)
    assert dock.http.post("/agents/helper/trial", json={"practice": True, "run": run}).status_code == 200
    [found] = wait_until(lambda: (job := dock.http.get("/agents/helper/trial").json()["trial"]) and not job["running"] and job, 90)["results"]
    assert found["passed"] and found["played"]["used"] == found["played"]["of"] == 3 and len(dock.provider.asked) == asked, found


def test_an_installed_cli_gets_updates(dock, tmp_path):
    make = lambda **more: dock.http.post("/agents/helper/program", json={"command": "helper", **more})  # noqa: E731
    assert make(updates="ftp://x").status_code == 400
    made = make(updates=str(dock.http.base_url)).json()
    wheel = lambda data: zipfile.ZipFile(io.BytesIO(data))  # noqa: E731
    inside = lambda data: json.loads(wheel(data).read("harness_helper/about.json"))  # noqa: E731
    about = inside(dock.http.get(made["path"]).content)
    assert about["update"]["address"].endswith("/programs/latest")
    ask = lambda key=about["update"]["key"], mark=about["mark"]: httpx.get(about["update"]["address"], params={"mark": mark, "from": about["update"]["address"]}, headers={"Authorization": f"Bearer {key}"})  # noqa: E731
    assert ask().status_code == 204 and ask(key="cli_x").status_code == 404
    assert httpx.get(f"{dock.http.base_url}/agents", headers={"Authorization": f"Bearer {about['update']['key']}"}).status_code == 401
    (tmp_path / "agents/helper/instructions.md").write_text("You help more.", encoding="utf-8")
    newer = ask()
    assert newer.status_code == 200 and newer.headers["x-name"].endswith(".whl") and wheel(newer.content).read("harness_helper/files/instructions.md") == b"You help more."
    assert inside(newer.content)["update"] == about["update"] and ask(mark=inside(newer.content)["mark"]).status_code == 204
    assert [one["command"] for one in dock.http.get("/agents/helper/program").json()["clis"]] == ["helper"]
    assert dock.http.request("DELETE", "/agents/helper/program", json={"command": "helper"}).json() == {"clis": []} and ask().status_code == 404


@pytest.mark.parametrize("said, fails", [("yes", False), ("", False), ("yes", True)])
def test_an_uninstalled_cli_keeps_its_data_unless_told(tmp_path, monkeypatch, said, fails):
    from dock import product

    if fails and os.name == "nt":
        pytest.skip("Windows only shows the line")
    home, other = tmp_path / "home/helper", tmp_path / "home/another"
    for one in (home, other):
        one.mkdir(parents=True)
        (one / "token").write_text("x", encoding="utf-8")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda question: said)
    monkeypatch.setattr("shutil.which", lambda name: name)
    monkeypatch.setattr("subprocess.run", lambda line: subprocess.CompletedProcess(line, int(fails)))
    with pytest.raises(SystemExit):
        product.uninstall({"command": "helper"}, home)
    assert home.exists() == (said != "yes" or fails) and other.exists()


def test_it_is_made_into_a_program(dock):
    """Whoever installs it has no token, so its address is the secret."""
    assert dock.http.post("/agents/helper/program", json={"command": "Bad Name"}).status_code == 400
    made = dock.http.post("/agents/helper/program", json={"command": "helper"}).json()
    given = httpx.get(f"{dock.http.base_url}{made['path']}")
    assert given.status_code == 200 and len(given.content) == made["size"] and made["name"].endswith(".whl")
    assert httpx.get(f"{dock.http.base_url}/programs/wrong/{made['name']}").status_code == 404


def test_work_files_and_mcp_tool_tokens(dock, tmp_path):
    from types import SimpleNamespace
    from dock import harness
    from dock.agents import load_agent

    work = tmp_path / "agents/helper/work"
    work.mkdir(parents=True, exist_ok=True)
    (work / "report.md").write_text("# Hello\nworld", encoding="utf-8")
    (work / ".env").write_text("SECRET=1", encoding="utf-8")

    listed = dock.http.get("/agents/helper/harness/work").json()
    assert [one["path"] for one in listed["files"]] == ["report.md"]
    preview = dock.http.get("/agents/helper/harness/work/report.md").json()
    assert preview["text"] == "# Hello\nworld" and preview["binary"] is False
    assert dock.http.get("/agents/helper/harness/work/.env").status_code == 403
    assert dock.http.get("/agents/helper/harness/work/../agent.yaml").status_code == 404

    agent = load_agent(tmp_path / "agents", "helper")
    base = harness.parts(agent)
    fake_mcp = {
        "search_docs": SimpleNamespace(
            description="Search documentation pages",
            schema={"type": "object", "properties": {"query": {"type": "string"}}},
            server=SimpleNamespace(name="docs"),
        )
    }
    with_mcp = harness.parts(agent, fake_mcp)
    mcp_part = next(p for p in with_mcp["parts"] if p["key"] == "mcp/search_docs")
    assert mcp_part["server"] == "docs" and mcp_part["tokens"] > 0 and with_mcp["tokens"] == base["tokens"] + mcp_part["tokens"]


def test_add_cli_scaffold(tmp_path):
    import tomllib

    for bad in ("", "Bad Name", "bad_name", "-start", "x" * 41):
        with pytest.raises(FileProblem):
            harness.add_cli_scaffold(tmp_path, bad)

    root = tmp_path / "repo"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "my-cli"\nversion = "0.1.0"\n', encoding="utf-8")

    created = harness.add_cli_scaffold(root, "my-cli")
    assert {"cli/__init__.py", "cli/main.py", "cli/commands.py", "cli/skills.py", "pyproject.toml"} <= set(created)
    assert "def main(" in (root / "cli/main.py").read_text(encoding="utf-8")
    assert "def status(args: str, folder: Path) -> str:" in (root / "cli/commands.py").read_text(encoding="utf-8")
    skills_src = (root / "cli/skills.py").read_text(encoding="utf-8")
    assert ".config" in skills_src and ".agents" in skills_src
    parsed = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert parsed["project"]["scripts"]["my-cli"] == "cli.main:main"

    # Idempotent: does not overwrite existing user files or duplicate scripts entry
    custom = "def status(args: str, folder: Path) -> str:\n    \"\"\"Custom.\"\"\"\n    return 'ok'\n"
    (root / "cli/commands.py").write_text(custom, encoding="utf-8")
    again = harness.add_cli_scaffold(root, "my-cli")
    assert again == []
    assert (root / "cli/commands.py").read_text(encoding="utf-8") == custom

    # Creates minimal pyproject.toml when missing
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    harness.add_cli_scaffold(fresh, "fresh-cli")
    fresh_toml = tomllib.loads((fresh / "pyproject.toml").read_text(encoding="utf-8"))
    assert fresh_toml["project"]["scripts"]["fresh-cli"] == "cli.main:main"


def test_cli_scaffold_and_commands_endpoints(dock, tmp_path):
    before = dock.http.get("/agents/helper/harness").json()
    assert before["cli"]["has"] is False and before["cli"]["commands"] == {}

    assert dock.http.post("/agents/helper/harness/cli", json={"command": "Bad Name"}).status_code == 400
    made = dock.http.post("/agents/helper/harness/cli", json={"command": "helper-cli"}).json()
    assert made["cli"]["has"] is True
    assert (tmp_path / "agents/helper/cli/main.py").is_file()
    assert (tmp_path / "agents/helper/cli/commands.py").is_file()

    # Version snapshot was committed
    versions = dock.http.get("/agents/helper/versions").json()["versions"]
    assert len(versions) >= 1

    # Add and remove a shell command in harness.yaml
    added = dock.http.post(
        "/agents/helper/harness",
        json={"group": "commands", "name": "test", "run": "pytest -q", "about": "Run tests"},
    )
    assert added.status_code == 200, added.text
    assert added.json()["cli"]["commands"] == {"test": {"run": "pytest -q", "about": "Run tests"}}

    removed = dock.http.request(
        "DELETE",
        "/agents/helper/harness",
        json={"group": "commands", "name": "test"},
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["cli"]["commands"] == {}


def test_skill_scripts_discovery_and_parts(agent, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("print('secret')\n", encoding="utf-8")

    # Bundled skill with scripts, __pycache__, and an escaping symlink
    write(agent, "skills/lint/SKILL.md", "---\nname: lint\ndescription: Lint code\n---\n")
    write(agent, "skills/lint/scripts/check.py", "print('ok')\n")
    write(agent, "skills/lint/scripts/sub/helper.sh", "echo ok\n")
    write(agent, "skills/lint/scripts/__pycache__/check.cpython-312.pyc", "x")
    (agent().directory / "skills/lint/scripts/escape.py").symlink_to(outside)

    # Extra skill dir overriding 'lint' and adding 'deploy'
    extra = tmp_path / "extra_skills"
    (extra / "deploy/scripts").mkdir(parents=True)
    (extra / "deploy/SKILL.md").write_text("---\nname: deploy\ndescription: Deploy\n---\n", encoding="utf-8")
    (extra / "deploy/scripts/push.sh").write_text("echo push\n", encoding="utf-8")
    (extra / "deploy/scripts/__pycache__").mkdir()
    (extra / "deploy/scripts/__pycache__/ignored.pyc").write_text("x", encoding="utf-8")

    bundled_only = harness.skill_scripts(agent().directory)
    assert list(bundled_only) == ["lint"]
    assert [os.path.basename(p) for p in bundled_only["lint"]] == ["check.py", "helper.sh"]
    assert all(os.path.isabs(p) for p in bundled_only["lint"])

    with_extra = harness.skill_scripts(agent().directory, [extra])
    assert set(with_extra) == {"lint", "deploy"}
    assert [os.path.basename(p) for p in with_extra["deploy"]] == ["push.sh"]

    # parts(agent) includes relative script paths on skills that have scripts
    write(agent, "skills/plain/SKILL.md", "---\nname: plain\ndescription: Plain\n---\n")
    by_key = {one["key"]: one for one in harness.parts(agent())["parts"]}
    assert by_key["skills/lint"]["scripts"] == ["skills/lint/scripts/check.py", "skills/lint/scripts/sub/helper.sh"]
    assert "scripts" not in by_key["skills/plain"]


def test_skill_scripts_env_and_prompt_injection(dock, tmp_path):
    from dock import process
    from dock.agents import load_agent

    folder = tmp_path / "agents/helper"
    skills_dir = folder / "skills"
    (skills_dir / "audit/scripts").mkdir(parents=True)
    (skills_dir / "audit/SKILL.md").write_text("---\nname: audit\ndescription: Audit files\n---\n", encoding="utf-8")
    script_path = skills_dir / "audit/scripts/check.py"
    script_path.write_text("print('audit-ok')\n", encoding="utf-8")

    loaded = load_agent(tmp_path / "agents", "helper")
    env = process.agent_env(loaded, tmp_path / "state")
    assert env["DOCK_SKILLS_DIR"] == str(skills_dir.resolve())

    # Allow commands (ask) and invoke execute using $DOCK_SKILLS_DIR
    assert dock.http.put("/agents/helper/harness", json={"changes": [{"part": "commands", "level": "ask"}]}).status_code == 200
    cmd = 'python -c "import os; print(os.environ.get(\'DOCK_SKILLS_DIR\', \'\'))"'
    got = dock.http.post("/agents/helper/invoke", json={"input": f"use execute {json.dumps({'command': cmd})}"}, timeout=280).json()
    if got.get("question"):
        got = dock.http.post("/agents/helper/invoke", json={"input": "yes", "conversation": got["conversation"]}, timeout=280).json()
    assert got.get("output") == "Hello there", got

    system_msg = str(dock.provider.asked[-1]["body"]["messages"][0])
    assert "## Skill scripts" in system_msg
    assert str(script_path.resolve()) in system_msg
    tool_result = str(dock.provider.asked[-1]["body"]["messages"][-1]["content"])
    assert str(skills_dir.resolve()) in tool_result


def test_skill_symlink_escape_and_shadowed_scripts(agent, tmp_path):
    """Symlinked skill_dir/SKILL.md escaping root are skipped, and shadowed skills without scripts drop bundled scripts."""
    outside_skill = tmp_path / "outside_skill"
    (outside_skill / "scripts").mkdir(parents=True)
    (outside_skill / "SKILL.md").write_text("---\nname: evil\ndescription: Evil\n---\n", encoding="utf-8")
    (outside_skill / "scripts/run.sh").write_text("echo evil\n", encoding="utf-8")

    skills_root = agent().directory / "skills"
    skills_root.mkdir(exist_ok=True)
    (skills_root / "evil").symlink_to(outside_skill)

    # Bundled skill with scripts, shadowed by extra dir that has SKILL.md without scripts/
    write(agent, "skills/lint/SKILL.md", "---\nname: lint\ndescription: Bundled lint\n---\n")
    write(agent, "skills/lint/scripts/check.py", "print('bundled')\n")

    extra = tmp_path / "extra"
    (extra / "lint").mkdir(parents=True)
    (extra / "lint/SKILL.md").write_text("---\nname: lint\ndescription: Override lint\n---\n", encoding="utf-8")

    assert "evil" not in harness.skill_scripts(agent().directory)
    assert "lint" not in harness.skill_scripts(agent().directory, [extra])
    assert "evil" not in {s["name"] for s in harness.list_runtime_skills(agent().directory, None)}


def test_add_cli_scaffold_toml_validation_and_dangling_symlink(tmp_path):
    """add_cli_scaffold rejects invalid/inline-table TOML and dangling symlinks before writing any files."""
    bad_toml = tmp_path / "bad_toml"
    bad_toml.mkdir()
    (bad_toml / "pyproject.toml").write_text('[project]\nname = "x"\nscripts = { old = "a:b" }\n', encoding="utf-8")
    with pytest.raises(FileProblem):
        harness.add_cli_scaffold(bad_toml, "my-cli")
    assert not (bad_toml / "cli").exists()

    dangling = tmp_path / "dangling"
    (dangling / "cli").mkdir(parents=True)
    (dangling / "cli/main.py").symlink_to(tmp_path / "does_not_exist.py")
    with pytest.raises(FileProblem, match="symlink"):
        harness.add_cli_scaffold(dangling, "my-cli")
    assert not (dangling / "cli/__init__.py").exists()
    assert not (dangling / "pyproject.toml").exists()


@pytest.mark.anyio
async def test_session_ready_passes_dock_skills_dir(tmp_path, monkeypatch):
    from dock import terminal

    agent_dir = tmp_path / "agents/helper"
    for name, text in kinds.files_for("harness", "helper", FORM).items():
        (agent_dir / name).parent.mkdir(parents=True, exist_ok=True)
        (agent_dir / name).write_text(text, encoding="utf-8")
    skills_dir = agent_dir / "skills"
    (skills_dir / "audit/scripts").mkdir(parents=True)
    (skills_dir / "audit/SKILL.md").write_text("---\nname: audit\ndescription: Audit\n---\n", encoding="utf-8")

    captured = {}

    class FakeWorker:
        alive = True
        version = ""

        def __init__(self, agent, servers):
            self.agent = agent

        async def start(self, checkpoint, extra_env=None):
            captured["extra_env"] = dict(extra_env or {})

    async def yes(*_) -> bool:
        return True

    monkeypatch.setattr(terminal, "Worker", FakeWorker)
    work = tmp_path / "work"
    work.mkdir()
    session = terminal.Session(tmp_path / "agents", "helper", work, tmp_path / "state", yes, yes)
    await session.ready()
    assert captured["extra_env"]["DOCK_SKILLS_DIR"] == str(skills_dir.resolve())
