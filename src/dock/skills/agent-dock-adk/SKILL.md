---
name: agent-dock-adk
description: Use when writing, changing or repairing a Google ADK agent for agent-dock, including sub-agents, workflows, tools and models that are not Gemini.
---

# Google ADK in agent-dock

agent.yaml has `framework: adk`. `entry` is an agent, or a function that returns one and may take `model`. Not a `Runner`: agent-dock runs
the agent and saves its sessions.

```python
from google.adk.agents import LlmAgent


def build(model: str | None) -> LlmAgent:
    llm = model or "gemini-2.5-flash"  # reads GOOGLE_API_KEY
    translator = LlmAgent(name="translator", model=llm, description="Translates a text.", instruction="Reply with the translation only.")
    return LlmAgent(name="front_desk", model=llm, instruction="Find out what the person wants, and hand over.", sub_agents=[translator])
```

- `SequentialAgent`, `ParallelAgent` and `LoopAgent` can be the entry too.
- A sub-agent needs a `description`: the others choose by it. An agent object belongs to one parent only.
- The person's message is the input. Leave `input` and `output` out of agent.yaml. With `takes` it is JSON as text; with `returns`, tell the agent to reply with JSON only, and which fields.
- Text files of the person are part of the message; pictures and PDF only with `accepts` in agent.yaml. A tool gives a file with `await give_file(path)` from `dock_tools`, and `files()` there lists what came.
- Tools are functions with type hints and a docstring, in `tools=[...]`. One that needs a yes first: `FunctionTool(pay, require_confirmation=True)`.
- Other models go through `LiteLlm(model="deepseek/deepseek-flash")` from `google.adk.models.lite_llm`, with `litellm[mcp]==1.106.2` in pyproject.toml.
- Copy the version of `google-adk` from an agent that already works here, such as `agents/language-desk/pyproject.toml`.
- Keep each agent in a variable of its own inside the function. Then a person can go on changing them on the picture.
