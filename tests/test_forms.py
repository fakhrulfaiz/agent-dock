"""JSON in and out: takes and returns in agent.yaml."""

import json

import pytest

from dock import forms
from helpers import said, state_of, write_agent, write_crew
from samples import write_program, write_python

FORM = "takes: {amount: number, currency: [USD, EUR], note: optional text}\nreturns: {total: number}\n"

GRAPH = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    amount: float
    currency: str
    note: str
    total: float

builder = StateGraph(State)
builder.add_node("Add", lambda s: {"total": s["amount"] * 2 if s["currency"] == "USD" else "much"})
builder.add_edge(START, "Add")
builder.add_edge("Add", END)
"""

CREW = """
import json
from crewai import Agent, Crew, Task
from crewai.llms.base_llm import BaseLLM

class Fake(BaseLLM):
    def call(self, messages, *args, from_task=None, **kwargs):
        amount, currency = from_task.description.split()[1:3]
        return "Thought: done\\nFinal Answer: " + (json.dumps({"total": float(amount) * 2}) if currency == "USD" else '{"total": "much"}')

worker = Agent(role="Work", goal="g", backstory="b", llm=Fake(model="fake"))
crew = Crew(agents=[worker], tasks=[Task(description="Add {amount} {currency}", expected_output="text", agent=worker)])
"""

FUNCTION = """
def run(message, context):
    return {"total": context.data["amount"] * 2 if context.data["currency"] == "USD" else "much"}
"""

PROGRAM = """
import json, sys
for line in sys.stdin:
    asked = json.loads(line)
    if asked["op"] == "load":
        print(json.dumps({"type": "loaded", "ok": True, "protocol": 1}), flush=True)
    elif asked["op"] == "run":
        data = asked["data"]
        reply = "Here you are:" if data["currency"] == "EUR" else "```json\\n" + json.dumps({"total": data["amount"] * 2}) + "\\n```"
        print(json.dumps({"type": "done", "run": asked["run"], "reply": reply}), flush=True)
"""


def test_what_is_wrong_is_one_sentence():
    schema = forms.read({"amount": "number", "currency": ["USD", "EUR"], "note": "optional text"}, "takes")
    assert forms.wrong(schema, {"amount": 3, "currency": "USD"}) is None
    for value, words in (({"currency": "USD"}, "amount is missing"), ({"amount": "3", "currency": "USD"}, "amount must be a number"),
                         ({"amount": 3, "currency": "MYR"}, "currency must be one of USD, EUR"), ({"amount": 3, "currency": "USD", "x": 1}, "there is no field x")):
        assert forms.wrong(schema, value) == words
    for value in ({"amount": "money"}, ["amount"], {"type": "object", "properties": {"a": {"$ref": "https://example.com/a"}}}, {"type": "object", "properties": {"a": {"type": 3}}}):
        with pytest.raises(ValueError, match="takes in agent.yaml|of takes"):
            forms.read(value, "takes")


def write(kind: str, agents):
    if kind == "langgraph":
        folder = write_agent(agents, "sample", GRAPH)
    elif kind == "crewai":
        folder = write_crew(agents, "sample", CREW, "crew:crew")
    else:
        folder = (write_python if kind == "python" else write_program)(agents)
        (folder / "agent.py").write_text(FUNCTION if kind == "python" else PROGRAM, encoding="utf-8")
    with (folder / "agent.yaml").open("a", encoding="utf-8") as file:
        file.write(FORM)
    return folder


@pytest.mark.parametrize("kind", ["langgraph", "crewai", "python", "program"])
def test_an_object_in_and_an_object_out(server, tmp_path, kind):
    write(kind, tmp_path / "agents")
    dock = server()
    name = dock.http.get("/agents").json()["agents"][0]["name"]
    params = dock.params("c", "")
    params["message"]["parts"] = [{"data": {"amount": 30, "currency": "USD"}}]
    task = dock.http.post("/agents/sample/a2a", json=dock.body("SendMessage", params)).json()["result"]["task"]
    assert state_of(task) == "COMPLETED", said(task)
    [text, data] = task["artifacts"][-1]["parts"]
    assert json.loads(text["text"]) == data["data"] == {"total": 60}

    # The same as text, for programs that send only that. And each side can be wrong.
    assert state_of(dock.send("sample", "c2", '{"amount": 1, "currency": "USD"}')) == "COMPLETED"
    assert said(dock.send("sample", "c3", "30 dollars")) == f"The message to {name} must be a JSON object with amount, currency, note"
    assert said(dock.send("sample", "c3", '{"amount": 1}')) == f"The message to {name} does not fit: currency is missing"
    assert said(dock.send("sample", "c4", '{"amount": 1, "currency": "EUR"}')).startswith("The reply ")


def test_an_agent_without_takes_refuses_data(server, tmp_path):
    write_python(tmp_path / "agents")
    dock = server()
    params = dock.params("c", "")
    params["message"]["parts"] = [{"data": {"a": 1}}]
    assert said(dock.http.post("/agents/sample/a2a", json=dock.body("SendMessage", params)).json()["result"]["task"]) == "This agent takes text only"
