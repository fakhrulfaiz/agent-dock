"""LangGraph: one process for all conversations of an agent, which it saves itself."""

from __future__ import annotations

import json

from dock import starters
from dock.edit.langgraph import TOOL, Editor
from dock.kinds.kind import Kind, Starter
from dock.starters import TIME_ZONES, Model, literal, project, text_field, tools_field

PACKAGES = ["langgraph==1.3.5", "langgraph-checkpoint-sqlite==3.2.0"]


def chat_agent(agent_id: str, data: dict) -> dict[str, str]:
    model, tools = Model(data), tools_field(data)
    prompt = text_field(data, "prompt", "Prompt")
    about = model.about
    imports = [f"from {about['module']} import {about['class']}", "from langchain_core.messages import SystemMessage",
               "from langchain_core.runnables import RunnableConfig",
               "from langgraph.graph import END, START, StateGraph, add_messages"]
    if tools:
        imports.append("from langgraph.prebuilt import ToolNode, tools_condition")
    bind = ".bind_tools(TOOLS)" if tools else ""
    use_tools = f"\nfrom tools import {', '.join(tools)}\n" if tools else ""
    listed = f"\nTOOLS = [{', '.join(tools)}]" if tools else ""
    system = "import os\n" if model.key else ""
    wiring = (
        'builder.add_node("tools", ToolNode(TOOLS))\nbuilder.add_edge(START, "model")\n'
        'builder.add_conditional_edges("model", tools_condition)\nbuilder.add_edge("tools", "model")\n'
        if tools else 'builder.add_edge(START, "model")\nbuilder.add_edge("model", END)\n'
    )
    if tools:
        imports[3] = "from langgraph.graph import START, StateGraph, add_messages"
    graph = f'''{system}from typing import Annotated, TypedDict

{chr(10).join(sorted(imports))}
{use_tools}
PROMPT = {literal(prompt)}

MODEL = {literal(model.name)}{listed}


class State(TypedDict):
    messages: Annotated[list, add_messages]


async def model(state: State, config: RunnableConfig):
    name = config["configurable"].get("model", MODEL)
    llm = {about['class']}(model=name, {model.arguments()}, stream_usage=True){bind}
    return {{"messages": [await llm.ainvoke([SystemMessage(PROMPT), *state["messages"]])]}}


builder = StateGraph(State)
builder.add_node("model", model)
{wiring}'''
    files = {
        "agent.yaml": starters.about(
            data, framework="langgraph", entry="graph:builder", model=model.name, env=[model.key] if model.key else None,
        ),
        "graph.py": graph,
        "pyproject.toml": project(agent_id, [about["package"], *PACKAGES, *([TIME_ZONES] if "current_time" in tools else [])]),
    }
    if tools:
        files["tools.py"] = starters.tools_file(tools, TOOL)
    return files


def blank(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="langgraph", entry="graph:builder"),
        "graph.py": starters.example("graph.py"),
        "pyproject.toml": project(agent_id, PACKAGES),
    }


def elsewhere(agent) -> dict[str, str]:
    """For LangGraph's own server, and for Aegra, which reads the same file."""
    module, _, name = agent.entry.partition(":")
    path = module.replace(".", "/")
    path = f"{path}/__init__.py" if (agent.directory / path).is_dir() else f"{path}.py"
    about = {"python_version": "3.12", "dependencies": ["."], "graphs": {agent.id: f"./{path}:{name}"}, "env": ".env"}
    return {"langgraph.json": json.dumps(about, indent=2) + "\n"}


KIND = Kind(
    elsewhere=elsewhere,
    asks_note="On the picture, choose Add node, then Another agent. For a model that decides by itself, in code: [*mcp_tools(\"agents\")], from dock_tools.",
    tools_note="To let a model use them, choose Add node, then Tools for a model. In code: [*mcp_tools(\"github\")], from dock_tools.",
    packages=tuple(PACKAGES), made_by={
        "langgraph": ("StateGraph", "create_react_agent"), "langchain.agents": ("create_agent",), "deepagents": ("create_deep_agent",),
    },
    docs="https://docs.langchain.com/_llms/agent-runtime/build/python.txt",
    name="LangGraph", picture=True, editor=Editor, icon="langgraph", state=True, again=True, adapter="_dock_langgraph", file="graph.py", shared=True,
    input_label="Field the message goes in", output=True,
    starters=(
        Starter("chat", "Chat agent", chat_agent, form="prompt", about="A model with your prompt and a few tools. You describe it here, without code."),
        Starter("langgraph", "Blank LangGraph", blank, blank=True, about="A very small graph in Python that opens in Code."),
    ),
)
