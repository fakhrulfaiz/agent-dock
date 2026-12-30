---
name: agent-dock-deepagents
description: Use when writing, changing or repairing a harness for agent-dock, an agent on Deep Agents with files, commands, skills, memory and subagents.
---

# A harness (Deep Agents) in agent-dock

agent.yaml has `framework: deepagents` and `entry: harness:agent`. Its parts are files, and `harness.py` puts them together with `create_deep_agent`:

- `instructions.md`: the system prompt.
- `skills/<name>/SKILL.md`: how to do one kind of work. The model sees `name` and `description` and reads the rest when it needs it, so say in `description` when to use it. `name` is the name of the folder.
- `subagents/<name>.md`: between lines of `---` a `description`, and when wanted `tools` (names from tools.py) and `model`; then its instructions. It starts with a clean conversation.
- `tools.py`: functions with type hints, a docstring and `@tool` from `langchain_core.tools`. All of them are used.
- `memory/MEMORY.md`: what it remembers in every conversation. Leave alone what the agent wrote there.
- `harness.yaml`: `may` with `read`, `change` and `commands`, and `tools` with a line for each, take `allow`, `ask` or `"off"` (in quotes). `without` lists parts that are off, such as `skills/invoice`.

Rules:

- Change the files of the parts before `harness.py`. Most wishes need no change there.
- Do not loosen `harness.yaml` unless the person asked for exactly that. Say so when a task needs it.
- Commands always ask without `runs_in: fence` or a sandbox, also with `commands: allow`. Do not take that check out of `harness.py`.
- Its paths begin at the folder it works in: `/list.txt` is `work/list.txt`, or in `folder` of agent.yaml. `/skills/` and `/memory/` are those folders. Commands do not see these two by such paths.
- Everything in `instructions.md` and `memory/MEMORY.md` goes with each message, and so does each description. Keep them short; put long how-to in a skill.
- Give `create_deep_agent` no checkpointer: agent-dock keeps each conversation.
- pyproject.toml needs `deepagents`, `langgraph`, `langgraph-checkpoint-sqlite` and the package of the model. Keep the versions that are there.
