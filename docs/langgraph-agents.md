# LangGraph agents

agent-dock runs an ordinary LangGraph `StateGraph`. `entry` names the variable it is in. agent-dock saves each conversation, so the graph needs no
checkpointer.

`entry` can also be a compiled graph, such as `graph = builder.compile()` or `agent = create_agent(…)`, or a function without arguments that returns
one. To change the graph on the picture, name the `StateGraph` itself. A graph that waits with `interrupt_before` or `interrupt_after` does not
load: ask with `interrupt("…")` in the node instead.

```yaml
name: Chat
description: A plain chat with a DeepSeek model
entry: graph:builder       # the variable "builder" in graph.py
model: deepseek-flash
models: [deepseek-flash, deepseek-v4-pro]
env: [DEEPSEEK_API_KEY]
```

The agent's `pyproject.toml` needs `langgraph` and `langgraph-checkpoint-sqlite`. Copy one from
`agents/chat` or `agents/approve-expense`.

To begin with a way of working that is more than a chat, such as planning, review, or several agents, choose an [architecture](admin-page.md#architectures) under **New**.

For a larger graph, look at [`agents/trip-planner`](../agents/trip-planner). Its code is in folders, and it uses parallel branches,
`Send`, a graph inside the graph, a tools node, `Command`, a retry, a loop and two questions. It needs no key. For code in folders, the
`entry` has dots: `trip.graph:builder`.

## Where the message goes

- If the graph's state has a `messages` field, your message is added there. The graph sees the
  whole conversation each time.
- Otherwise, the message goes into the state's one text field.
- If there are several fields to choose from, name the one you mean with `input` in `agent.yaml`.

- With [`takes`](agent-yaml.md#json-in-and-out) in `agent.yaml`, the message is an object, and each of its fields goes into the field of the state with the same name.

## Where the reply comes from

- With a `messages` field, the reply is the last assistant message.
- Otherwise, it is the one text field.
- If there are several, name one with `output`.
- With [`returns`](agent-yaml.md#json-in-and-out), it is an object made of the fields named there.

`uv run dock check <id>` shows what was chosen. The rest of the state is saved too, and is still
there when the next message in the same conversation arrives.

## An agent inside a node

When the function of a node makes a graph of its own and runs it, the picture shows that graph inside the node, and a run shows its steps. It is read from the code, so names and lines have to be written
out there, not made in a loop. `create_agent` and `create_react_agent` are known too. A node whose model goes to its tools and back is shown as an agent; one that only asks a model is a step. Tools of
MCP servers that the code gives to `MultiServerMCPClient` are named with their command or address and the variables they need. **Show tools** starts them and lists their tools.

A node that runs several graphs shows each one, without lines between them, as the code does not say plainly which comes first. A graph can also be kept in an object, as in `self.graph`. When two of them have
a node with the same name, a run does not show which of the two it was.

## The state

The state is what the nodes share. Each node reads fields from it, and returns the fields it wants to change. It is a class in your code:

```python
class State(TypedDict):
    text: str
    city: NotRequired[str]
```

You can also change it on the page: open **Graph** and press **State**, with [editing](admin-page.md#editing) on. It shows each field, what it holds,
and which nodes read and write it.

- **Add field** takes a name and what it holds. It is empty until a node returns a value for it, so read it with `state.get("city")`.
- **A list that grows** keeps what was in it. In any other field the newest value counts.
- **Change field** gives it another name everywhere in the nodes, or another type. When the old name also stands somewhere else, the page names the
  line and changes nothing.
- **Remove field** works when no node uses it any more.
- When a second text field would make it unclear where your message goes, `input` and `output` are written into `agent.yaml` for you.

This works when the state is a `TypedDict`, a Pydantic model or a dataclass in the agent's files.

## Choosing a model

The caller can pick one of the `models` in `agent.yaml`. Read the choice in your node:

```python
from langchain_core.runnables import RunnableConfig

async def model(state: State, config: RunnableConfig):
    name = config["configurable"].get("model", "deepseek-flash")
    llm = ChatDeepSeek(model=name, stream_usage=True)
    return {"messages": [await llm.ainvoke(state["messages"])]}
```

`stream_usage=True` makes the model report how many tokens it used, which agent-dock passes on.

Any model LangChain supports will do. Add its package to `pyproject.toml` and its key to `env`.

## Asking a question

Call `interrupt` with a question. The run pauses, the person sees the question, and their next
message in the conversation is the answer. The wait can last days and survives a restart.

```python
from langgraph.types import interrupt

def ask(state: State):
    reply = interrupt("Send the email? (yes or no)")
    if reply.strip().lower() == "yes":
        send_email(state)
    return {"answer": "Done"}
```

When the answer arrives, LangGraph runs that node again from its first line. Do the things that
must happen only once after the `interrupt`, as above, or in the node before.

Give names to choose from, and the person sees them as buttons:

```python
    reply = interrupt({"question": "Send the email?", "choices": ["Send", "Leave it"]})
```

A person can still write something else, so treat what you do not know as a no. On the picture, **Add**, then **Router**, with **Decided by** a person writes this for you.

## What the graph chose

When a function of `add_conditional_edges` picks the next node, the chat shows it as a step, such as **Chose graphrag**. When a model was asked for it, open the step to read what
it answered. Nothing has to be added to the code. That a model called a tool, or that the graph ended, is not told apart.

## Streaming the reply

The reply appears word by word when it comes from a model call in the last node: one with a single
edge, to `END`, in a graph where no node has two plain edges going out. In other graphs the reply
arrives in one piece when it is ready. The steps are shown live either way.

If that last node makes another model call that is not the reply, keep it out of the stream:

```python
llm = ChatDeepSeek(model=name).with_config(tags=["nostream"])
```

## Stopping

Write nodes as `async def` and use `await` for slow calls. Stop then takes effect at once.

A node that blocks, such as a long loop in a plain `def`, cannot be stopped from outside. After 5
seconds agent-dock ends the agent's process. That also ends the other conversations that agent is
working on at that moment, though what they had saved is kept.

After a stop, the next message starts the graph from the beginning, with the saved state.

## Run again from a step

When a late step failed, or you changed its code, begin with that step instead of sending the message once more: the round arrow beside a step of a run.
You can also change the state after a step and go on from there, or have runs wait at a node. See [Run again from a step](run-again.md).

## Begin with more than the message

When your state has other fields, **{ }** below the message box fills them in for the next message: the name of a customer, a switch, a list of documents.
Fields that you leave empty are not set.

## Tools of MCP servers

`from dock_tools import mcp_tools`, then `TOOLS = [*mcp_tools("github")]`. See [MCP servers](mcp-servers.md#how-each-kind-of-agent-uses-them).

## Asking another agent

A node can ask another agent, of any kind: `await ask_agent("writer", state["topic"])`, from `dock_tools`. See [Agents that ask other agents](other-agents.md).

## Files

Text files become part of the message. Pictures and PDF files go to the model when you turn them on. `give_file` from `dock_tools` gives a file to the person. See [Files and pictures](files.md).

## Limits

- One field receives the message. A graph that needs several filled in cannot be used directly.
