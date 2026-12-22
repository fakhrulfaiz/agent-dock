"""Input and output mapping, and which nodes may stream."""

from typing import TypedDict

import pytest
from langgraph.graph import END, START, StateGraph

from helpers import reply_of, said, state_of, write_agent
from dock.worker._dock_langgraph import Problem, choose_input, choose_output, fields_of, final_nodes


class OneText(TypedDict):
    topic: str


class Two(TypedDict):
    topic: str
    city: str


def test_input_and_output_fields():
    assert choose_input(fields_of(OneText), None) == "topic"
    assert choose_input(fields_of(Two), "city") == "city"
    assert choose_output(fields_of(Two), "city") == "city"
    assert choose_output(fields_of(OneText), None) == "topic"
    with pytest.raises(Problem, match="Set input"):
        choose_input(fields_of(Two), None)
    with pytest.raises(Problem, match="Set output"):
        choose_output(fields_of(Two), None)


def test_only_a_node_that_must_end_the_run_may_stream():
    builder = StateGraph(OneText)
    for name in ("first", "last"):
        builder.add_node(name, lambda state: {})
    builder.add_edge(START, "first")
    builder.add_edge("first", "last")
    builder.add_edge("last", END)
    assert final_nodes(builder) == {"last"}
    builder.add_edge(START, "last")  # fan-out: nothing is certain
    assert final_nodes(builder) == set()


def test_streamed_reply_has_no_inner_text_and_usage_is_reported(server, tmp_path):
    write_agent(tmp_path / "agents", "talk", """
        from typing import Annotated, TypedDict
        from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
        from langchain_core.messages import AIMessage
        from langgraph.graph import END, START, StateGraph, add_messages

        class State(TypedDict):
            messages: Annotated[list, add_messages]

        def think(state):
            model = GenericFakeChatModel(messages=iter([AIMessage("secret plan")]))
            model.invoke("x")
            usage = {"input_tokens": 3, "output_tokens": 4, "total_tokens": 7}
            return {"messages": [AIMessage("inner draft", usage_metadata=usage)]}

        def answer(state):
            model = GenericFakeChatModel(messages=iter([AIMessage("the final answer")]))
            return {"messages": [model.invoke(state["messages"])]}

        builder = StateGraph(State)
        builder.add_node("think", think)
        builder.add_node("answer", answer)
        builder.add_edge(START, "think")
        builder.add_edge("think", "answer")
        builder.add_edge("answer", END)
    """)
    events = list(server().stream("talk", "c1", "hi"))
    chunks = [e["artifactUpdate"] for e in events if "artifactUpdate" in e]
    assert len(chunks) > 2  # streamed
    assert "".join(c["artifact"]["parts"][0]["text"] for c in chunks) == "the final answer"
    statuses = [e["statusUpdate"] for e in events if "statusUpdate" in e]
    assert [s["metadata"]["step"] for s in statuses[:-1] if "step" in s["metadata"]] == ["think", "answer"]
    assert statuses[-1]["metadata"]["usage"] == {"input_tokens": 3, "output_tokens": 4, "cached_tokens": 0}


def test_text_graph_and_a_graph_that_cannot_be_served(server, tmp_path):
    write_agent(tmp_path / "agents", "upper", """
        from typing import TypedDict
        from langgraph.graph import END, START, StateGraph

        class State(TypedDict):
            topic: str
            summary: str

        builder = StateGraph(State)
        builder.add_node("shout", lambda s: {"summary": s["topic"].upper()})
        builder.add_edge(START, "shout")
        builder.add_edge("shout", END)
    """, "input: topic\noutput: summary\n")
    write_agent(tmp_path / "agents", "two", """
        from typing import TypedDict
        from langgraph.graph import END, START, StateGraph

        class State(TypedDict):
            a: str
            b: str

        builder = StateGraph(State)
        builder.add_node("n", lambda s: {})
        builder.add_edge(START, "n")
        builder.add_edge("n", END)
    """)
    dock = server()
    task = dock.send("upper", "c1", "one", messages=[{"id": "a", "text": "one"}, {"id": "b", "text": "two"}])
    assert reply_of(task) == "ONE\n\nTWO"
    failed = dock.send("two", "c1", "hi")
    assert state_of(failed) == "FAILED" and "Set input" in said(failed)
    rows = {a["id"]: a for a in dock.http.get("/agents").json()["agents"]}
    assert rows["two"]["state"] == "failed" and "Set input" in rows["two"]["problem"]
