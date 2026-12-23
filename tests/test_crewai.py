"""CrewAI crews with a fake model: replies, steps, usage, stopping, and nothing sent to CrewAI."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from helpers import reply_of, said, state_of, wait_until, write_crew

pytestmark = pytest.mark.usefixtures("crew_environment")

# Any attempt to reach the network is written to `network` and refused.
FAKE = """
    import sys, time

    def refuse_network(event, args):
        if event == "socket.connect" and args[1][0] == "127.0.0.1":
            return  # how asyncio makes its own pair of sockets on Windows
        if event in ("socket.connect", "socket.getaddrinfo"):
            with open("network", "a") as f:
                f.write(f"{event} {args}\\n")
            raise OSError("no network in tests")

    sys.addaudithook(refuse_network)

    from crewai import Agent, Crew, Task
    from crewai.events.types.llm_events import LLMCallType
    from crewai.llms.base_llm import BaseLLM, llm_call_context

    class Fake(BaseLLM):
        def call(self, messages, *args, from_task=None, from_agent=None, **kwargs):
            asked = from_task.description.split(": ", 1)[1]
            with open("calls", "a") as f:
                f.write(f"{from_agent.role} {asked}\\n")
            if "slow" in asked:
                time.sleep(1.5)
            if "block" in asked:
                time.sleep(60)
            if asked == "boom":
                raise ValueError("the model broke")
            print("noise on stdout {}")
            with llm_call_context():
                self._emit_call_completed_event(
                    response="", call_type=LLMCallType.LLM_CALL,
                    usage={"prompt_tokens": 3, "completion_tokens": 4, "cached_tokens": 1},
                )
            return f"Thought: done\\nFinal Answer: {from_agent.role} on {asked} with {self.model}"

    shared = Fake(model="fixed")

    def build(model=None, **more):
        llm = Fake(model=model) if model else shared
        one, two = (Agent(role=r, goal="g", backstory="b", llm=llm) for r in ("Researcher", "Writer"))
        first = Task(description="Research: {topic}", expected_output='JSON like {"a": 1}', agent=one)
        second = Task(description="Write: {topic}", expected_output="text", agent=two, **more)
        return Crew(agents=[one, two], tasks=[first, second], verbose=True, tracing=True, share_crew=True)

    crew = build()
"""


PROJECT = """
    from crewai.project import CrewBase, agent, crew, task

    @CrewBase
    class Shop:
        agents_config, tasks_config = "agents.yaml", "tasks.yaml"

        @agent
        def writer(self):
            return Agent(config=self.agents_config["writer"], llm=shared)

        @task
        def write(self):
            return Task(config=self.tasks_config["write"])

        @crew
        def crew(self):
            return Crew(agents=self.agents, tasks=self.tasks)
"""


def test_the_way_crewai_makes_a_project(server, tmp_path):
    folder = write_crew(tmp_path / "agents", "shop", FAKE + PROJECT, entry="crew:Shop")
    (folder / "agents.yaml").write_text("writer: {role: Writer, goal: g, backstory: b}\n", encoding="utf-8")
    (folder / "tasks.yaml").write_text("write: {description: 'Write: {topic}', expected_output: text, agent: writer}\n", encoding="utf-8")
    dock = server()
    for text in ("tea", "milk"):
        assert reply_of(dock.send("shop", text, text)) == f"Writer on {text} with fixed"


def steps_of(events: list[dict]) -> list[str]:
    statuses = [e["statusUpdate"] for e in events if "statusUpdate" in e]
    return [s["metadata"]["step"] for s in statuses if "step" in s.get("metadata", {})]


def test_replies_steps_usage_and_no_shared_state(server, tmp_path):
    made = write_crew(tmp_path / "agents", "made", FAKE, extra="model: small\nmodels: [small, big]\n")
    write_crew(tmp_path / "agents", "fixed", FAKE, entry="crew:crew")
    home = tmp_path / "home"
    (home / "AppData/Local").mkdir(parents=True)  # every home on Windows has it, and Windows looks it up there
    dock = server({"HOME": str(home), "USERPROFILE": str(home), "CREWAI_TRACING_ENABLED": "true"})

    # Two conversations at once: neither sees the other's steps, usage or text.
    with ThreadPoolExecutor() as pool:
        both = [
            pool.submit(lambda a=agent, c=context: list(dock.stream(a, c, f"slow {c}", message_id="m1")))
            for agent in ("made", "fixed") for context in ("c1", "c2")
        ]
        results = [f.result() for f in both]
    for events, (model, context) in zip(results, [(m, c) for m in ("small", "fixed") for c in ("c1", "c2")]):
        assert steps_of(events) == ["Researcher", "Writer"], dock.log()[-6000:]
        text = "".join(p["text"] for e in events if "artifactUpdate" in e for p in e["artifactUpdate"]["artifact"]["parts"])
        assert text == f"Writer on slow {context} with {model}"
        end = events[-1]["statusUpdate"]
        assert state_of(end) == "COMPLETED"
        assert end["metadata"]["usage"] == {"input_tokens": 6, "output_tokens": 8, "cached_tokens": 2}

    calls = (made / "calls").read_text()
    assert reply_of(dock.send("made", "c1", "slow c1", message_id="m1")) == "Writer on slow c1 with small"
    assert (made / "calls").read_text() == calls  # a repeated message runs nothing
    assert reply_of(dock.send("made", "c1", "{topic} again", model="big")) == "Writer on {topic} again with big"
    failed = dock.send("made", "c1", "boom")
    assert state_of(failed) == "FAILED" and said(failed) == "the model broke"

    assert "noise on stdout" in dock.log()
    assert not (made / "network").exists() and not (tmp_path / "agents/fixed/network").exists()
    assert (tmp_path / "state/made.crewai").is_dir()
    assert [p.name for p in home.rglob("*") if "crewai" in p.name.lower()] == []


def start(dock, context: str, text: str, agent: str = "crew"):
    """Sends a message; returns its stream and task id."""
    stream = dock.stream(agent, context, text)
    return stream, next(stream)["task"]["id"]


def cancel(dock, task_id: str, agent: str = "crew") -> str:
    return state_of(dock.rpc(agent, "CancelTask", {"id": task_id})["result"])


def test_stop_is_quick_and_leaves_other_conversations_alone(server, tmp_path):
    calls = write_crew(tmp_path / "agents", "crew", FAKE) / "calls"
    called = lambda line: calls.exists() and line in calls.read_text().splitlines()
    dock = server({"DOCK_CREW_PROCESSES": "2"})
    blocked, task_id = start(dock, "c1", "block")
    wait_until(lambda: called("Researcher block"), 60)  # the first process loads CrewAI alone
    other, _ = start(dock, "c2", "slow other")
    wait_until(lambda: called("Researcher slow other"), 60)
    assert {r["context"]: (r["state"], r["step"]) for r in dock.http.get("/runs").json()["runs"]} == {
        "c1": ("running", "Researcher"), "c2": ("running", "Researcher"),
    }

    # Both processes are taken: a third message waits, and can be stopped while it does.
    waiting, waiting_id = start(dock, "c3", "never")
    wait_until(lambda: "waiting" in [r["state"] for r in dock.http.get("/runs").json()["runs"]])
    assert cancel(dock, waiting_id) == "CANCELED"
    assert state_of(list(waiting)[-1]["statusUpdate"]) == "CANCELED"

    started = time.monotonic()
    with ThreadPoolExecutor() as pool:
        stopped = pool.submit(cancel, dock, task_id)
        time.sleep(0.01)  # while it is being stopped, or just after
        following = pool.submit(dock.send, "crew", "c1", "next")
        assert stopped.result() == "CANCELED" and time.monotonic() - started < (3 if sys.platform == "win32" else 1)
        assert reply_of(following.result()) == "Writer on next with fixed"
    assert state_of(list(blocked)[-1]["statusUpdate"]) == "CANCELED"
    assert steps_of(events := list(other)) == ["Researcher", "Writer"]
    assert state_of(events[-1]["statusUpdate"]) == "COMPLETED"
    assert not called("Writer block") and not called("Researcher never")


def test_check_and_run(tmp_path):
    agents = tmp_path / "agents"
    two = FAKE.replace("Write: {topic}", "Write: {topic} in {language}")
    write_crew(agents, "good", FAKE)
    write_crew(agents, "two", two)
    write_crew(agents, "unfilled", two, extra="input: topic\n")
    write_crew(agents, "none", FAKE.replace("{topic}", "tea"))
    write_crew(agents, "human", FAKE + "\n    asking = build(human_input=True)\n", entry="crew:asking")
    write_crew(agents, "memory", FAKE.replace("verbose=True", "memory=True"))
    env = {**os.environ, "DOCK_AGENTS_DIR": str(agents), "DOCK_STATE_DIR": str(tmp_path / "state")}

    def dock(*command):
        done = subprocess.run([sys.executable, "-m", "dock", *command], env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        return done.returncode, done.stdout

    commands = [("check", a) for a in ("good", "two", "unfilled", "none", "human", "memory")] + [("run", "good", "tea")]
    with ThreadPoolExecutor(3) as pool:
        good, two, unfilled, none, human, memory, ran = pool.map(lambda c: dock(*c), commands)
    assert memory[0] == 0 and "Warning: The crew has memory" in memory[1] and "Warning" not in good[1]
    assert good[0] == 0 and "message goes to: topic" in good[1] and good[1].endswith("OK\n")
    assert two[0] == 1 and "several placeholders: topic, language. Set input" in two[1]
    assert unfilled[0] == 1 and "other placeholders: language" in unfilled[1]
    assert none[0] == 1 and "no {placeholder}" in none[1]
    assert human[0] == 1 and "human_input=True" in human[1]
    assert ran == (0, "Writer on tea with fixed\n")


def test_files_the_way_each_provider_takes_them():
    from dock.worker.dock_tools import for_provider as parts_for

    shown = [("[picture 1]", {"type": "image/png", "data": "cGlj"}), ("[picture 2]", {"type": "application/pdf", "data": "cGRm"})]
    kinds = lambda parts: [next(k for k in ("image_url", "file", "source", "inlineData", "image", "document", "text") if k in p) for p in parts]  # noqa: E731
    assert kinds(parts_for("openai", shown)) == ["text", "image_url", "text", "file"]
    assert parts_for("openai", shown)[3]["file"]["file_data"] == "data:application/pdf;base64,cGRm"
    assert kinds(parts_for("anthropic", shown)) == ["text", "image_url", "text", "source"]  # CrewAI turns the picture itself
    assert kinds(parts_for("gemini", shown)) == ["text", "inlineData", "text", "inlineData"]
    bedrock = parts_for("bedrock", shown)
    assert kinds(bedrock) == ["text", "image", "text", "document"] and bedrock[3]["document"]["source"]["bytes"] == b"pdf" and "type" not in bedrock[0]
