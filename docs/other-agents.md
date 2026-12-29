# Agents that ask other agents

An agent can use another agent the way it uses a tool. The two can be of different kinds: a LangGraph graph can ask a crew, and a Python function can ask
Claude Code. Each keeps its own model, keys, tools and [limits](limits.md). The other one can also run [on another computer](agents-elsewhere.md).

## Turn it on

Open the agent, then **Settings**, then **Other agents**. Choose an agent under **Add an agent** and press **Save**.

- **When to ask it** is for the model that decides. Empty, it reads the description of the other agent.
- **Before each time**: **Ask me** stops and asks you before the other agent gets anything.

In `agent.yaml` it looks like this. The names are those of the folders:

```yaml
agents: [writer, translator]
```

```yaml
agents:
  writer: {about: Writes poems and letters}
  payer: {ask: true}
```

## Ask one

| Kind | How it asks |
|---|---|
| CrewAI, Google ADK, Pydantic AI, coding agents | Their model gets a tool for each agent, `ask_writer`, and decides by itself |
| LangGraph | A node of its own, or a tool for a model |
| Python function | `context.ask_agent("writer", "A poem about rain")` |
| JavaScript, Go | `await run.askAgent("writer", "…")`, `run.AskAgent("writer", "…")` |

For a graph, choose **Add** and **Node** on the picture, then **Another agent**: which agent, which field of the state it gets, and where its reply goes. In code:

```python
from dock_tools import ask_agent

async def write(state: State):
    return {"draft": await ask_agent("writer", state["topic"])}
```

In a function that is not `async`, use `ask_agent_and_wait`. For a model that decides by itself, use `mcp_tools("agents")` like the
[tools of an MCP server](mcp-servers.md#how-each-kind-of-agent-uses-them).

An agent that [takes JSON](agent-yaml.md#json-in-and-out) gets an object: `ask_agent("sum", {"a": 1, "b": 2})`. A model sees its fields by itself.

To pass [files](files.md#use-them-in-code) on, name them: `ask_agent("reader", "What is in it?", files=["bill.pdf"])`, `run.askAgent("reader", "…", ["bill.pdf"])` or
`run.AskAgent("reader", "…", "bill.pdf")`. A model can name them too.

## What to know

- The other agent sees nothing of the conversation. Send all it needs. Each time is a new conversation for it.
- When it asks a question, you get that question in the chat of the first agent, and your answer goes back to it.
- **Stop** ends both. So does the time limit of the first agent.
- When it fails, a model reads why and can go on. In code, `ask_agent` raises an error with the reason.
- Its messages are under its own **Runs**, with **Asked by**. Its tokens count for itself.
- Agents that ask each other in a circle are refused, as they could wait for ever. At most 5 agents can wait for each other.
- When you [try a change or run tests](tests.md), the other agent is tried in a copy too, and gets no entry under **Runs**. Files are not passed on then.
- An app with a token for the first agent can cause messages to the others through it, but cannot reach them itself.
