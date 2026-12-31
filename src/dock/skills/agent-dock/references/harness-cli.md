# Harness CLI, Custom Commands & Harness Best Practices

## Built-in CLI (Get as CLI)
Never write a Click, Typer, or argparse CLI for a harness. **Get as CLI** bundles the harness with Agent dock's CLI runtime (`<name>`, `-p`, `-c`, `acp`, `update`, `uninstall`), including:
- `@file` autocomplete and image attachments (`.png`, `.jpg`, `.gif`, `.webp`; secrets like `.env` are automatically hidden)
- `/undo` (revert file changes), `/limit` & `/price` (with built-in model prices), `/parts`, `/model`, `/new`, `/resume`, `/key`
- Per-folder **Always allow this command here** (`/allow`, `/allow clear`; any changed command asks again)
- Background commands (`/jobs`, `/jobs start <cmd>`, `/jobs read <id>`, `/jobs stop <id|all>`) and harness tools `start_background`, `list_background`, `read_background`, `stop_background` when `commands` is enabled in `harness.yaml` (all end when the CLI exits)
- Custom look (name, accent colour, opening words) and opt-in **Runs** reporting (`/runs on|off`)

## Adding custom `/commands` to a harness CLI
Choose the right mechanism:
1. **Prompt / LLM workflow (`/review`, `/explain`)** → Add `skills/<name>/SKILL.md`. Every enabled skill automatically becomes `/<name>` in the CLI.
2. **Deterministic shell command (0 LLM tokens, e.g. `/lint`, `/test`)** → Add under `commands:` in `harness.yaml`:
   ```yaml
   commands:
     lint: "uv run ruff check"
     test: {run: "uv run pytest {args}", about: "Run the test suite"}
   ```
   Runs directly in the trusted project folder with secret-like env vars stripped.
3. **Deterministic Python command (0 LLM tokens)** → Add a public function in `commands.py` beside `harness.py` (no `dock` imports needed; docstring becomes the `/` menu description):
   ```python
   from pathlib import Path

   def status(args: str, folder: Path) -> str:
       """Show project status."""
       return f"Working in {folder}"
   ```
   Function names with `_` become `-` in the CLI (`check_all` → `/check-all`). Built-in commands always take precedence.

## Sharing a harness CLI on GitHub
Two options depending on what the person wants:
- **Default (cleanest, zero extra files):** Use **Get as CLI** to build a self-contained `.whl` (attachable to a GitHub Release). Custom commands live in `harness.yaml` (`commands:`) or `commands.py`.
- **Optional `cli/` folder inside the harness (when the person wants CLI files in their GitHub repo):** Put custom Python commands in `cli/commands.py` (automatically loaded by Get as CLI just like `commands.py`) and a thin 5-line `cli/main.py` + `[project.scripts]` entry point calling `dock.product.main(Path(__file__).resolve().parent.parent)` with `agent-dock` as a dependency. Never copy `screen.py`/`terminal.py` into `cli/`.

## Harness token-efficiency best practices
- **Progressive disclosure:** `instructions.md`, `memory/MEMORY.md`, and every skill/subagent `description` go with **every** turn. Keep `instructions.md` short (< 500 tokens) and put detailed workflows in `skills/<name>/SKILL.md` (with optional `references/` or `scripts/`).
- **Skill descriptions:** State clearly *what* the skill does and *when* to trigger it so the model loads it only when needed.
- **Subagents (`subagents/<name>.md`):** Use for heavy search, code review, or multi-step research so intermediate tool outputs stay isolated from the main conversation.
- **Tools (`tools.py`):** Use `@tool` for deterministic Python actions; keep docstrings concise and return compact outputs.
