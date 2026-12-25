# Python functions

An agent can be one Python function, without a framework. It gets the message and returns the reply. Use it for a
script you already have, or with any library, such as a model provider's own.

```yaml
name: Shopping list
description: Keeps a shopping list. Each message adds to it
framework: python
entry: agent:run           # the function "run" in agent.py
```

```python
def run(message, context):
    return f"You said: {message}"
```

The complete example is in [`agents/shopping-list`](../agents/shopping-list). It needs no key:

```sh
uv run dock run shopping-list "Milk"
```

`async def` works too. The packages the function needs go in its
[`pyproject.toml`](agent-yaml.md#packages).

## Streaming the reply

`yield` the reply in pieces, and people see it grow:

```python
def run(message, context):
    yield "Hello "
    yield message
```

The reply must be text. What you `print` goes to the service log, not to the person.

## The conversation

`context.history` has what was said before in this conversation, oldest first:

```python
[{"role": "user", "content": "Milk"}, {"role": "assistant", "content": "Your list: ..."}]
```

Many model libraries take this form as it is. A function that asks a model looks like this:

```python
import os
from openai import OpenAI

def run(message, context):
    client = OpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    messages = [*context.history, {"role": "user", "content": message}]
    for part in client.chat.completions.create(model=context.model, messages=messages, stream=True):
        if part.choices and part.choices[0].delta.content:
            yield part.choices[0].delta.content
```

It needs `openai` in its `pyproject.toml`, and `model` and `env` in [`agent.yaml`](agent-yaml.md).

A function does not tell how many tokens it used. With a [connection](keys.md#keep-a-key-away-from-the-agent) agent-dock counts them, and the code
above works without a change.

- agent-dock keeps the whole conversation, also over a restart. The function gets the latest 50 messages with their replies.
- A message that failed or was stopped is not in the history.
- Keep nothing else in variables between messages. The next message may go to another process.

## What else is in `context`

| | |
|---|---|
| `context.step("Searching")` | Shows what the function does now. The step before it is done |
| `context.step("Search", query)`, `context.gave(found)` | The same, with what goes into the step and what came out. Kept only with [`record: true`](agent-yaml.md#what-goes-in-and-out-of-steps) |
| `context.data` | With [`takes`](agent-yaml.md#json-in-and-out) in `agent.yaml`: the message as a `dict`. With `returns`, return a `dict` |
| `context.files` | The [files](files.md) that came with the message: `name`, `type`, `size` and `path` |
| `context.file("chart.png")` | Gives the person a file |
| `context.model` | The model the caller chose, or `model` from `agent.yaml` |
| `context.use("name", …)` | Uses a tool of an [MCP server](mcp-servers.md) and returns its answer. `context.tools` lists them |
| `context.show("plan", […])` | Shows a value on [a web page](web-page.md#let-the-page-see-more), when `shows` in `agent.yaml` has its name in `state` |
| `context.think("piece")` | What a model thinks before it answers. The page shows it, and a web page with `reasoning: true` under `shows` |
| `context.page` | With [`page_state`](web-page.md#let-the-page-change-something): what a web page has set |
| `context.used("search", {"query": "tea"}, answer)` | Says that the function used a tool of its own. A web page sees it when `shows` has its name in `tools` |
| `context.ask_agent("writer", "…")` | Asks [another agent](other-agents.md) and returns its reply |
| `context.look("name", …)` | The same, but returns the answer and a list of its pictures: `type`, such as `image/png`, and `data` in base64 |
| `context.conversation_id` | The same for all messages of one conversation |

## Several at once

Each running message has a process of its own, so Stop is immediate, also when the function blocks, and leaves other
conversations alone. One agent works on up to 4 messages at a time; more wait for their turn. Change that with
[`DOCK_CREW_PROCESSES`](settings.md).

## What is not supported

- **Questions.** A function cannot stop halfway and wait for an answer. Use a
  [LangGraph agent](langgraph-agents.md#asking-a-question) for that. A function can of course reply with a question, and
  find the answer as the next message.
- **A picture.** There is no graph to draw. Steps are shown in the chat and under Runs.
- **Token counts**, without a [connection](keys.md#keep-a-key-away-from-the-agent).
