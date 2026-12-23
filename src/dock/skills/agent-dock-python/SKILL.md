---
name: agent-dock-python
description: Use when an agent for agent-dock has none of the supported frameworks, or when existing code, a script or a service has to be wrapped so that it runs there.
---

# A Python function in agent-dock

agent.yaml has `framework: python`. `entry` is a function that gets the message and returns the reply as text, or yields it in pieces.

```python
from my_project.pipeline import answer_question  # code that was already there


def run(message, context):
    context.step("Look it up")  # shown as a step
    return answer_question(message, history=context.history)
```

- `context.history` is what was said before, as a list of `{"role", "content"}`. `context.model` is the model that was chosen.
- `context.ask_agent("writer", "…")` asks another agent, listed under `agents` in agent.yaml, and returns its reply. It raises when that one failed.
- `context.use("github_search_issues", query="login")` uses a tool of an MCP server in agent.yaml and returns text. `context.tools` lists them. `context.look(…)` is the same and returns `(text, pictures)`, each with `type` and base64 `data`.
- `context.files` are the files that came with the message, each with `name`, `type`, `size` and `path`. `context.file(path)` gives the person a file from the agent's folder or the temporary folder.
- With `takes` in agent.yaml, `context.data` is the message as a dict. With `returns`, return a dict.
- It can be `async def`. To send the reply piece by piece, use `yield`.
- Leave `input` and `output` out of agent.yaml.
- Each message runs in a process of its own. What must last goes into a file or a database, not into a global variable.
- Import heavy things inside the function if loading them is slow.
- For a script that does its work when it is imported: put that work into a function, or start the script with `subprocess` and return its output.
