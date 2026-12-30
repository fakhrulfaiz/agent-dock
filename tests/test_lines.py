"""Where a node comes from can be chosen again, also from a way out of a router, and a prompt can name what other nodes returned."""

from helpers import reply_of, write_agent
from test_edit import MODEL, WAYS, Bench

TALK = """
from typing import Annotated, NotRequired, TypedDict

from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_fake import ChatFake
from langgraph.graph import END, START, StateGraph, add_messages


class State(TypedDict):
    messages: Annotated[list, add_messages]
    sketch: NotRequired[str]
    tries: NotRequired[int]


def draft(state: State):
    return {"sketch": "a draft"}


def refine(state: State):
    return {"messages": [AIMessage("refined " + state.get("sketch", ""))]}


SIMPLIFY_PROMPT = "You just simplify things"


async def simplify(state: State, config: RunnableConfig):
    llm = ChatFake(model="fake")
    return {"messages": [await llm.ainvoke([SystemMessage(SIMPLIFY_PROMPT), *state["messages"]])]}


builder = StateGraph(State)
builder.add_node("draft", draft)
builder.add_node("simplify", simplify)
builder.add_node("refine", refine)
builder.add_edge(START, "draft")
builder.add_edge("draft", "simplify")
builder.add_edge("simplify", "refine")
builder.add_edge("refine", END)
"""


def bench_of(server, tmp_path, code=TALK, more=""):
    folder = write_agent(tmp_path / "agents", "one", code, more)
    (folder / "langchain_fake.py").write_text(MODEL, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    return dock, Bench(dock, "one"), folder / "graph.py"


def asked(dock):
    """What the stand-in for a model printed."""
    return dock.log()


def fields(dock, bench, node, action):
    offered = dock.http.get(bench.url).json()
    actions = offered["nodes"][node] if node else offered["board"]
    return {f["name"]: f for a in actions if a["id"] == action for f in a["fields"]}


def test_a_node_moves_to_a_way_of_a_router_and_back(server, tmp_path):
    dock, bench, _ = bench_of(server, tmp_path)
    ways = [{"name": "short", "to": "refine", "test": "contains", "text": "short"}]
    bench.do("router_between", "simplify → refine", name="choose", how="rule", reads="messages", ways=ways, otherwise="refine", rounds="2")
    offered = fields(dock, bench, "refine", "lines")
    assert offered["from"]["value"] == ["choose → short", "choose → otherwise"] and offered["to"]["value"] == ["__end__"]
    assert dict(offered["from"]["choices"])["choose → short"] == "choose: short"

    # `simplify` comes only from one way of the router; `draft` goes on to what came after it.
    bench.do("lines", "simplify", **{"from": ["choose → short"], "to": ["refine"]})
    _, lines = bench.graph()
    assert lines == {"__start__ → draft", "draft → choose", "choose → simplify", "choose → refine", "simplify → refine", "refine → __end__"}
    assert fields(dock, bench, "simplify", "lines")["from"]["value"] == ["choose → short"]
    assert reply_of(dock.send("one", "a", "hi")) == "refined a draft" and reply_of(dock.send("one", "b", "short")) == "refined a draft"
    ran = [[s["name"] for s in dock.http.get(f"/agents/one/runs/{run['id']}").json()["steps"]] for run in dock.http.get("/agents/one/runs").json()["runs"]]
    assert sorted("simplify" in names for names in ran) == [False, True]

    bench.do("lines", "simplify", **{"from": ["draft"], "to": ["choose"]})
    assert {"draft → simplify", "simplify → choose"} <= bench.graph()[1] and "choose → simplify" not in bench.graph()[1]
    for values, words in (({"from": []}, "at least one that leads"), ({"to": []}, "at least one that follows"), ({"from": ["choose → otherwise"], "to": ["choose"]}, "round for ever"),
                          ({"from": ["nobody"]}, "no such")):
        refused = bench.ask("lines", "simplify", **values)
        assert refused.status_code in (400, 422) and words in refused.json()["error"], refused.text


def test_two_ends_of_one_node_become_one(server, tmp_path):
    dock, bench, _ = bench_of(server, tmp_path, TALK + 'builder.add_edge("simplify", END)\n')
    assert fields(dock, bench, "simplify", "lines")["to"]["value"] == ["refine", "__end__"]
    bench.do("lines", "simplify", to=["refine"])
    assert "simplify → __end__" not in bench.graph()[1]
    bench.do("lines", "refine", **{"from": ["draft"]})
    assert {"draft → refine", "draft → simplify", "simplify → __end__"} <= bench.graph()[1]


def test_a_new_node_after_a_way_or_a_new_way(server, tmp_path):
    dock, bench, _ = bench_of(server, tmp_path)
    ways = [{"name": "short", "to": "refine", "test": "contains", "text": "short"}]
    bench.do("router_between", "simplify → refine", name="choose", how="rule", reads="messages", ways=ways, otherwise="__end__", rounds="2")
    code = 'def note(state):\n    return {"sketch": "noted"}\n'
    bench.do("add", name="note", what="function", code=code, after="choose → short")
    assert {"choose → note", "note → refine"} <= bench.graph()[1]
    bench.do("add", name="look", what="function", code=code.replace("note(", "look("), after="choose → +", way="long", says="tall")
    way = fields(dock, bench, "choose", "ways")["ways"]["value"]
    assert {"name": "long", "to": "look", "text": "tall", "test": "contains"} in way and "look → __end__" in bench.graph()[1]
    assert bench.ask("add", name="again", what="function", after="choose → +", way="Long", says="x").status_code == 400


def test_a_condition_of_the_author_leads_to_another_node(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", WAYS, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    mapped = [one for one, _ in fields(dock, bench, "", "add")["after"]["choices"] if " → " in one]
    for place in mapped:
        name = "n" + str(mapped.index(place))
        bench.do("add", name=name, what="function", after=place)
        assert f"{place.split(' → ')[0]} → {name}" in bench.graph()[1]
    assert (folder / "graph.py").exists()


def test_a_prompt_names_fields_and_the_model_gets_what_was_chosen(server, tmp_path):
    dock, bench, file = bench_of(server, tmp_path)
    offered = fields(dock, bench, "simplify", "change")
    assert offered["reads"]["value"] == offered["writes"]["value"] == "messages"  # it is still as the page writes it
    words = {f["name"]: f["prompt"] for f in dock.http.get(bench.url).json()["state"]["fields"]}
    assert words == {"messages": "{last_message}", "sketch": "{sketch}", "tries": "{tries}"}

    bench.do("change", "simplify", prompt='Simplify {sketch} for {last_message}, as {"json": 1} {nobody} {tries}', reads=":nothing", writes="sketch")
    code = file.read_text(encoding="utf-8")
    assert '*state["messages"]' not in code and 'return {"sketch": answer.text}' in code
    assert reply_of(dock.send("one", "a", "me")) == "refined Money."
    assert 'Simplify a draft for me, as {"json": 1} {nobody} ' in asked(dock)  # what the model really got
    again = fields(dock, bench, "simplify", "change")
    assert again["reads"]["value"] == ":nothing" and again["writes"]["value"] == "sketch" and "{sketch}" in again["prompt"]["value"]

    # A field with another name is still found by the prompt.
    bench.do("change_field", "state:sketch", name="text")
    code = file.read_text(encoding="utf-8")
    assert "{text}" in code and "{sketch}" not in code
    assert reply_of(dock.send("one", "b", "me")) == "refined Money."

    bench.do("add", name="last", what="model", prompt="Say {text}", reads="text", writes="messages", after="refine")
    assert reply_of(dock.send("one", "c", "me")).endswith("Money.")
    bench.do("change", "last", prompt="Say it", reads=":last", writes="messages")
    assert ".replace(" not in file.read_text(encoding="utf-8").split("async def last")[1].split("builder")[0]


def test_a_prompt_in_code_of_the_author(server, tmp_path):
    dock, bench, file = bench_of(server, tmp_path, TALK.replace("SystemMessage(SIMPLIFY_PROMPT)", 'SystemMessage(content="Be short")').replace("(state: State, config", "(given: State, config").replace('*state["messages"]]', '*given["messages"]]'))
    assert set(fields(dock, bench, "simplify", "change")) == {"prompt"}
    bench.do("change", "simplify", prompt="Shorten {sketch}")
    assert 'content="Shorten {sketch}".replace("{sketch}", given.get("sketch") or "")' in file.read_text(encoding="utf-8")
    bench.do("change", "simplify", prompt="Be short")
    assert 'SystemMessage(content="Be short")' in file.read_text(encoding="utf-8")
