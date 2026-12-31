---
name: agent-dock-langgraph
description: Use when writing, changing or repairing a LangGraph agent for agent-dock, including nodes, routers, loops, tools, parallel work and questions to the person.
---

# LangGraph in agent-dock

Packages: `langgraph==1.3.5` and `langgraph-checkpoint-sqlite==3.2.0`, and the package of the model, such as `langchain-deepseek`.

`entry` is a `StateGraph` that is **not compiled**, in a variable at the top level of a file, and no checkpointer: agent-dock compiles it and
saves the conversations. A compiled graph (`create_agent(…)`) or a function without arguments that returns one works too, but then the picture cannot
be changed. Never `interrupt_before` or `interrupt_after`.

```python
from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableConfig
from langchain_deepseek import ChatDeepSeek
from langgraph.graph import END, START, StateGraph, add_messages


class State(TypedDict):
    messages: Annotated[list, add_messages]


async def answer(state: State, config: RunnableConfig):
    name = config["configurable"].get("model", "deepseek-flash")  # what the caller chose
    llm = ChatDeepSeek(model=name, stream_usage=True)
    return {"messages": [await llm.ainvoke(state["messages"])]}


builder = StateGraph(State)
builder.add_node("answer", answer)
builder.add_edge(START, "answer")
builder.add_edge("answer", END)
```

## The state

- With `messages`, the message is added there and the last assistant message is the reply.
- Without it, one text field takes the message and one gives the reply. With several, name them with `input` and `output` in agent.yaml.
- With `takes` in agent.yaml, each of its fields must be in the state and is filled from the message. With `returns`, the reply is made of those fields. Leave `input` and `output` out then.
- Every other field must be allowed to be missing: `NotRequired[...]`, read with `state.get(...)`. Only the message is filled in at the start.
- A field and a node cannot have the same name.
- Fields that parallel branches write need a reducer: `Annotated[list, operator.add]`.

## Shapes

- **Choice:** `add_conditional_edges("node", choose, {"yes": "a", "no": "b"})`, or a node that returns `Command(goto=..., update=...)` and is
  added with `destinations=...`, so that the picture shows its lines.
- The chat shows what a function of `add_conditional_edges` chose, with the answer of the model it asked. So let that model give its reason too, in one short field. A choice by `Command` shows only the next node.
- **Loop:** a way back to an earlier node, with a counter in the state that ends it.
- **Tools:** `llm.bind_tools(TOOLS)`, `ToolNode(TOOLS)` and `tools_condition`.
- **Tools of a web page** (`page_tools` in agent.yaml): `*mcp_tools("page")` among the tools of the model.
- **Asking another agent** listed under `agents` in agent.yaml: `from dock_tools import ask_agent`, then `await ask_agent("writer", state["topic"])` in a node (`ask_agent_and_wait` when it is not async). For a model that decides: `*mcp_tools("agents")` among its tools. Send all it needs; it sees nothing of this conversation.
- **Tools of MCP servers in agent.yaml:** `from dock_tools import mcp_tools`, then `TOOLS = [*mcp_tools("github")]`. The file is part of agent-dock; install nothing. With `runs_in: desktop`, `mcp_tools("screen")` are the tools of its screen. LangChain models see the pictures in their answers.
- **Files:** Text files of the person are part of the message; pictures and PDF only with `accepts` in agent.yaml. A node or tool gives a file with `await give_file(path)` from `dock_tools`, and `files()` there lists what came.
- **The same work for each item:** return `[Send("node", {...}) for one in items]` from the function of a conditional edge.
- **Memory store across chats:** Agent dock automatically attaches a persistent SQLite `runtime.store` (`BaseStore`) when your graph does not compile its own store, and shows saved items under **Data → Memory**. Use `runtime.store.aput(...)` / `asearch(...)` instead of building a custom SQLite/JSON memory file.
- **Question to the person:** `reply = interrupt("Send it? (yes or no)")`. The node runs again from its first line after the answer, so do
  things that must happen once after the `interrupt`.

- **A late step that failed or was changed:** the person can run it again alone, under Runs, from the state saved before it. So put slow or costly work in a node of its own, before
  the part that is likely to change.

## A known architecture

Do not write one from nothing: `create_agent` with `reflection-langgraph`, `router-langgraph`, `plan-execute-langgraph`, `parallel-langgraph`,
`supervisor-langgraph` or `handoff-langgraph` (or `uv run dock new <template> <id>`) makes a working one with tests. Its prompts, limits and `TOOLS` are at the top of `graph.py`.

## Good to know

- Write nodes as `async def` and await slow calls. A node that blocks cannot be stopped on its own.
- The reply appears word by word when the last node calls the model. A model call that is not the reply: `.with_config(tags=["nostream"])`.
- Keep `add_node`, `add_edge` and `add_conditional_edges` at the top level with names written out, one statement each. Then a person can go
  on changing the graph on the picture.
