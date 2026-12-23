---
name: agent-dock-openai-agents
description: Use when writing, changing or repairing an agent of the OpenAI Agents SDK for agent-dock, including handoffs, tools, approvals and models that are not from OpenAI.
---

# OpenAI Agents SDK in agent-dock

agent.yaml has `framework: openai-agents`. `entry` is an `Agent`, or a function that returns one and may take `model`.

```python
import os

from agents import Agent, OpenAIChatCompletionsModel
from openai import AsyncOpenAI

from tools import find_order, pay_back


def build(model: str | None) -> Agent:
    client = AsyncOpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    llm = OpenAIChatCompletionsModel(model or "deepseek-flash", client)
    refunds = Agent(name="refunds", model=llm, handoff_description="Pays money back", instructions="Look up the order first.", tools=[find_order, pay_back])
    front_desk = Agent(name="front_desk", model=llm, instructions="Find out what the person wants, and hand over.", handoffs=[refunds])
    return front_desk
```

- Do not call `Runner`, and make no `Session`: agent-dock runs the agent, and keeps each conversation. Do not turn tracing on; it sends every run to OpenAI.
- An agent in `handoffs` needs a `handoff_description`: the others choose by it. The one that spoke last gets the next message, so let agents hand back when that makes sense.
- Tools are functions with type hints, a docstring and `@function_tool` from `agents`. One that needs a yes first: `@function_tool(needs_approval=True)`.
- An error in a tool does not reach the person or the model in its own words. Return a sentence that says what went wrong instead.
- The person's message is the input. Leave `input` and `output` out of agent.yaml. With `takes` it is JSON as text; with `returns`, tell the agent to reply with JSON only, and which fields.
- Text files of the person are part of the message; pictures and PDF only with `accepts` in agent.yaml. A tool gives a file with `await give_file(path)` from `dock_tools`, and `files()` there lists what came.
- Every service with the API of OpenAI works through `OpenAIChatCompletionsModel` with its own `base_url`. Tools that run at OpenAI, such as `WebSearchTool`, need a model of OpenAI by its name.
- Copy the version of `openai-agents` from an agent that already works here, such as `agents/help-desk/pyproject.toml`.
- Keep each agent in a variable of its own inside the function. Then a person can go on changing them on the picture.
