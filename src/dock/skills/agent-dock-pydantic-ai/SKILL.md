---
name: agent-dock-pydantic-ai
description: Use when writing, changing or repairing a Pydantic AI agent for agent-dock, including its instructions, tools, approvals and providers.
---

# Pydantic AI in agent-dock

agent.yaml has `framework: pydantic-ai`. `entry` is an `Agent`, or a function that returns one and may take `model`.

```python
import os

from pydantic_ai import Agent, Tool
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.deepseek import DeepSeekProvider

from tools import add_reminder, delete_reminder


def build(model: str | None) -> Agent:
    llm = OpenAIChatModel(model or "deepseek-flash", provider=DeepSeekProvider(api_key=os.environ["DEEPSEEK_API_KEY"]))
    return Agent(
        model=llm, name="keeper", instructions="You keep the person's reminders.",
        tools=[add_reminder, Tool(delete_reminder, requires_approval=True)],  # asks the person first
    )
```

- The person's message is the input. Leave `input` and `output` out of agent.yaml. With `takes` it is JSON as text; with `returns`, tell the agent to reply with JSON only, and which fields.
- Text files of the person are part of the message; pictures and PDF only with `accepts` in agent.yaml. A tool gives a file with `await give_file(path)` from `dock_tools`, and `files()` there lists what came.
- Tools are functions with type hints and a docstring.
- Do not call `run` or `run_sync`: agent-dock runs the agent, and keeps each conversation.
- `pydantic-ai-slim[openai]` is enough for OpenAI, DeepSeek and services with the same API. Other providers need their own extra.
- Copy the version of `pydantic-ai-slim` from an agent that already works here, such as `agents/reminders/pyproject.toml`.
- Keep the `Agent(...)` in the entry's file with its options written out. Then a person can go on changing it on the picture.
