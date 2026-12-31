---
name: agent-dock
description: Use when making, changing, repairing or bringing in an agent for agent-dock (a folder with agent.yaml), in any framework, or when talking to agents that run there.
---

# Agents for agent-dock

An agent is a folder with code, `agent.yaml`, and `pyproject.toml` (for non-Python, `framework: program` needs only `agent.yaml`).

```yaml
name: Expense helper
description: Says whether an expense is allowed
framework: langgraph        # langgraph, deepagents, crewai, adk, pydantic-ai, openai-agents, python, program, or a2a
entry: graph:builder        # module:object (e.g. graph.py -> builder; app.main:run -> app/main.py)
model: deepseek-flash       # optional; models: [...] for caller choices
env: [DEEPSEEK_API_KEY]     # NAME=OTHER maps another key; values: {...} for non-secrets; optional: [...]
# swap: deepseek/deepseek-flash   # swap models without code edits (also {embeddings: ollama/nomic-embed-text, "*": ...})
# connection: deepseek      # keep key in agent-dock and proxy requests (deepseek, openai, gemini)
# takes / returns / accepts / mcp / agents / shows / page_tools / serve / data / needs / setup / runs_in / network / limits / check
```

```toml
[project]
name = "expense-helper"
version = "0.1.0"
requires-python = ">=3.12,<3.15"
dependencies = ["langgraph==1.3.5"]  # exact versions

[tool.uv]
package = false
```

## Already built into Agent dock — do not rebuild

| If the person wants… | Use this built-in feature instead of writing it from scratch |
|---|---|
| Chat UI, JSON API, AG-UI, or A2A | Automatic for every agent (`POST /agents/<id>/invoke`, `/ag-ui`, `/a2a`). Never add a server wrapper just to expose the agent. |
| Standalone CLI for a harness | **Get as CLI** bundles the harness + CLI runtime (`@file` & pictures, `/undo`, `/limit`, `/price`, `/parts`, `/allow`, `/jobs`, `/runs`, custom look, `acp`, `update`, `uninstall`). Never build a Click/Typer/argparse CLI. |
| Custom `/command` in a harness CLI | Prompt workflow → `skills/<name>/SKILL.md`. Deterministic shell/Python command (0 LLM tokens) → `commands:` in `harness.yaml` or `commands.py`. Both auto-wire into `/<name>`. |
| Another AI provider / local model / embeddings | `swap:` in `agent.yaml` (intercepts hardcoded provider URLs too; custom OpenAI-compatible providers live under Keys and accounts). Never rewrite client code unless asked. |
| Persistent cross-chat memory | LangGraph gets a persistent SQLite `runtime.store` (`BaseStore`) shown under **Data → Memory**. Harnesses have `memory/MEMORY.md`. |
| Model costs & money limits | Usual models ship with built-in prices; person overrides via page, `DOCK_PRICES`, or `/price`. |
| MCP tools, sub-agents, web tools | Declare `mcp:` or `agents:` in `agent.yaml` (Firecrawl search/scrape: `https://mcp.firecrawl.dev/v2/mcp`). |

## Core rules

- **Imports & loading:** Imports start at the agent's folder. Importing `entry` must not start work, wait for input, call a model, or require a DB/network; lazy-load heavy packages/models (`torch`, Hugging Face) inside functions.
- **Secrets & variables:** Agent sees only variables in `env` (no `.env`). Put non-secrets in `values`, optional keys in `optional`, DB addresses in `needs`. Never write keys to files. Never change the AI provider/model without the person's choice.
- **No terminal I/O:** One message in, text (or `returns` JSON) out. Never use `input()` or rely on `print()`. Give files with `give_file(path)` (`dock_tools`) or `context.file(path)`.
- **Stay in framework:** Keep external repos in their original framework (prefer wrapping over rewriting; only use harness/CLI features on harness agents).
- **Repair & check:** Read README/Dockerfile/scripts first, make the smallest fix, verify with `check_agent` / `uv run dock check <id>` (and `--practice` tests when present). Do not call paid models or weaken tests/checks. Look up framework APIs via `search_docs` / `read_docs` or `uv run dock docs`.

## Topic guides (read only when needed)

- `harness-cli.md` — Harness CLI, custom `/commands` (`harness.yaml` + `commands.py`), skills, background jobs, GitHub CLI option, harness token best practices
- `swap-and-keys.md` — `swap:`, embeddings, custom OpenAI-compatible providers, `connection:`, `values:`, `optional:`
- `data-and-needs.md` — Knowledge stores (`data:`), Docker services (`needs:`, `setup:`), and **Data → Memory**
- `web-app.md` — Web apps (`serve:`), static `ui/index.html`, `.dock/invoke`, `.dock/ag-ui`, `shows:`, `page_tools:`
- `testing.md` — `tests.yaml`, `--practice`, `compare_tests`, `keep_test`, answer `check:`
