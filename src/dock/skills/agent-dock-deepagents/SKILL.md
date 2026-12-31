---
name: agent-dock-deepagents
description: Use when writing, changing or repairing a harness for agent-dock, an agent on Deep Agents with files, commands, skills, memory, subagents, and a built-in CLI.
---

# A harness (Deep Agents) in agent-dock

`agent.yaml` has `framework: deepagents` and `entry: harness:agent`. Its parts are files, and `harness.py` puts them together with `create_deep_agent`:

- `instructions.md`: system prompt (sent every turn — keep short, < 500 tokens).
- `skills/<name>/SKILL.md`: on-demand workflows AND automatic `/<name>` CLI slash commands. The model sees only `name` and `description` first, so state clearly when to use it.
- `subagents/<name>.md`: isolated helper (`---` frontmatter with `description`, optional `tools` from `tools.py` and `model`; then instructions). Use for heavy search/review to keep the main context clean.
- `tools.py`: deterministic Python functions with type hints, concise docstring, and `@tool` from `langchain_core.tools`.
- `memory/MEMORY.md`: durable cross-chat memory (leave alone what the agent wrote there).
- `harness.yaml`: `may` (`read`, `change`, `commands`) and `tools` take `allow`, `ask`, or `"off"` (quoted); `without` lists disabled parts; `commands` maps custom zero-token CLI `/commands` (`lint: "uv run ruff check"` or `{run: ..., about: ...}`).
- `commands.py` (optional): plain Python functions with docstrings exposed as zero-token `/<name>` CLI commands (takes `()`, `(args)`, or `(args, folder)`).

## Built-in CLI — do not rebuild
- **Get as CLI** already builds a standalone CLI (`@file` & pictures, `/undo`, `/limit`, `/price`, `/parts`, `/allow`, `/jobs`, `/runs`, custom look, `acp`, `update`, `uninstall`). Never write a Click/Typer/argparse CLI.
- When `commands` is on in `harness.yaml`, `harness.py` already provides `start_background`, `list_background`, `read_background`, and `stop_background` tools (with `start_background` asking first).
- See `harness-cli.md` in guides for custom commands, GitHub CLI sharing options, and skill-generation best practices.

## Rules
- Edit part files before `harness.py`; most requests need no change to `harness.py`.
- Do not loosen `harness.yaml` unless explicitly asked; commands always ask without `runs_in: fence` or a sandbox.
- Virtual paths start at the working folder (`/list.txt`), with `/skills/` and `/memory/` mounted separately.
- Give `create_deep_agent` no checkpointer: agent-dock manages conversations.
- Keep pinned `deepagents`, `langgraph`, `langgraph-checkpoint-sqlite`, and model package versions in `pyproject.toml`.
