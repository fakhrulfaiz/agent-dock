# Backlog Items 1–8 — Unified Design

**Date:** 2026-12-31
**Scope:** Agent dock (`~/code/agent-dock`, Phases 1–4a) and Agentry desktop (`~/code/agentry-web/desktop/`, Phase 4b, Docker-free).
**Status:** Draft for approval.

## Intent and Why

Deliver the remaining high-value items from `docs/backlog.md` ("Now", items 1–8) as one ordered, testable roadmap without requiring Docker. Item 1 (comparing and improving harnesses) is already built (`src/dock/improving.py`, `src/dock/trials.py`); its remaining work folds cleanly into Phase 2 (Item 4). Agentry desktop already has a Docker-based `agent-dock` entry in `desktop/addon-setup.mjs`, so Phase 4b adds a Docker-free native supervisor (mirroring `desktop/hosted-sandboxes.mjs`) instead of depending on Docker or GHCR image publishing.

## Goals, Non-Goals, and Anti-Goals

**Goals:**
- **Phase 1 (Items 2 & 3 — Harness CLI & ACP):** Startup update notice in the standalone CLI; undo for files changed by a CLI command; forwarding host-provided MCP servers into `<name> acp`; image attachments in ACP messages.
- **Phase 2 (Items 1 & 4 — Harness Auto-Improve & Tests):** Run command-using tests without stalling at approval prompts; run tests in a temporary copy of a chosen folder; multi-round auto-improve; trigger improve from MCP and `dock improve`.
- **Phase 3 (Items 5 & 7 — Free Repairs & Import):** Google Cloud package-name mapping in `quick.py`; graceful recovery when an old `pip freeze` cannot resolve; zero-LLM wrapper generation for class/argument entry points; Import subfolder picker for 500+ file repos, settings-class key detection, long secret stand-ins, and folder paths with spaces.
- **Phase 4 (Items 6 & 8 — Model Swapping & Docker-Free Agentry Desktop Add-on):** Env-var model-name resolution across LangGraph/CrewAI/Pydantic AI, showing the actual answering model on the Graph, Gemini 3 tool-call thought-signature round-trips; plus a Docker-free native Agent dock add-on supervisor in Agentry desktop (`desktop/native-dock.mjs`) that downloads/starts/watches/stops Agent dock and connects it to the local Agentry API.

**Non-Goals:**
- Publishing Docker images to GHCR or modifying Docker-based `addon-setup.mjs` flows.
- Manual real-device verification checklists (Windows terminal, macOS, live Zed/Gemini 3 keys) — those stay as opt-in smoke checks, while all new logic is covered by automated unit/integration tests with stand-ins.
- Chat gateways (Telegram/WhatsApp) and webhooks (explicitly deferred).

**Anti-Goals:**
- Silently modifying a user's real project folder during tests or auto-improve (tests with commands must run in a copy or behind explicit test-mode approval).
- Auto-starting unknown imported code without user action.
- Breaking existing Docker add-on code in Agentry desktop for users who do have Docker.

## Constraints

- Python 3.14 target for Agent dock (`uv run pytest`, no new heavy runtime dependencies).
- Agentry desktop (`agentry-web/desktop/`): plain ESM `.mjs`, Node built-in test runner (`pnpm desktop:test`), child processes launched only with `childEnv(...)` allow-list and `guard.mjs` (`ELECTRON_RUN_AS_NODE=1` or shipped runtime, never raw `process.env`).
- All commits on `develop`, no AI attribution / `Co-Authored-By`, `web/` and `src/dock/page/` always committed together when UI changes.

## Approaches Considered

1. **Approach 1 — Harness-first, 4 vertical phases (Chosen):**
   - Phase 1 (Harness CLI & ACP) → Phase 2 (Improve & Tests) → Phase 3 (Free Repairs & Import) → Phase 4 (Model Swapping + Docker-free Agentry desktop add-on).
   - *Trade-offs:* Ships daily-driver harness improvements first; keeps Phases 1–4a completely inside `agent-dock` with independent test suites before touching `agentry-web` in Phase 4b.
2. **Approach 2 — Import & Reliability first, Harnesses second:**
   - Do Repairs/Import/Model Swapping first, then Harness CLI/ACP/Improve, deferring Item 8.
   - *Trade-offs:* Better for bulk-importing third-party GitHub repos immediately, but delays harness CLI/ACP and auto-improve work that is currently active.

## Design by Phase

### Phase 1 — Harness CLI & ACP (Items 2 & 3)
- **Update notice on CLI startup (`src/dock/product.py`, `src/dock/terminal.py`):** When `stamp.json` has an `updates` URL, run a non-blocking background version check (short 1.5s timeout, cached per day in CLI state) and print one subtle line on startup (`Update available — run <command> update`) without delaying the prompt.
- **Command-change undo (`src/dock/undo.py`, `src/dock/worker/_dock_undo.py`, `src/dock/terminal.py`):** Before a harness CLI command executes, snapshot tracked/untracked workspace files (using `git status`/temporary stash-like snapshot when inside a git repo, or a lightweight manifest copy of modified files in `.dock-undo/` for non-git folders with a size cap) so `/undo` can revert file changes made by the last command, not just file-tool edits.
- **Host-provided MCP servers in `<name> acp` (`src/dock/speaks.py` / `src/dock/product.py`):** Accept `mcpServers` passed in ACP `session/new` (stdio and HTTP/SSE configs), validate and merge them into the harness session's MCP tool list for that session without mutating `agent.yaml`.
- **Pictures in ACP messages (`src/dock/speaks.py`):** Decode ACP `image` content blocks (`data` base64 + `mimeType`) into the same attachment list used by chat/terminal so harnesses with vision models receive images over ACP.

### Phase 2 — Harness Auto-Improve & Tests (Items 1 & 4)
- **Tests with commands (`src/dock/trials.py`, `src/dock/cases.py`):** Add an opt-in per-test or per-run `allow_commands: true` / `folder_copy: true` flag. When a test runs in a temporary copy of the harness's work folder (or a user-chosen fixture folder), auto-approve file/command approvals inside that isolated copy so tests don't halt at `input_required` and never touch the real folder.
- **Multi-round auto-improve (`src/dock/improving.py`):** Allow `rounds` (default `1`, max `5`) in `Job`: after a round finds a winning change (`works`, `knows`, or `both`) that improves pass rate without regressing held-out tests and stays within `money` budget, apply it to the working copy, append the lesson to `lessons.md`, and start the next round until all tests pass, no improvement is found, or budget/rounds run out.
- **MCP & CLI entry points (`src/dock/server.py`, `src/dock/cli.py`):** Expose `improve_agent` tool over MCP (start/status/stop/apply) and `dock improve <agent> [--rounds N] [--money USD]` in the terminal, streaming round progress and final diff summary.

### Phase 3 — Free Repairs & Import Hardening (Items 5 & 7)
- **Google Cloud package mapping (`src/dock/known_modules.txt`, `src/dock/quick.py`):** Add `google.cloud.*` submodule mappings (e.g. `google.cloud.storage:google-cloud-storage`, `bigquery`, `firestore`, `pubsub_v1`, `aiplatform`, `secretmanager`, `vision`, `texttospeech`, `speech`, `translate`) and prefix fallback `google.cloud.<x>` → `google-cloud-<x>` validated against `known_packages.txt`.
- **Unresolvable old `pip freeze` recovery (`src/dock/quick.py`):** When `uv` fails with `CLASHES` on a requirements list where most lines are `==`-pinned (`pip freeze` pattern), relax transitive pins (keeping only packages imported in `.py` files, unpinned) into a clean dependency list and retry.
- **Zero-LLM wrapper for class/argument entries (`src/dock/quick.py`, `src/dock/bring.py`):** When loading fails because the entry is a class (no-arg `__init__` or `@dataclass` with defaults) or a zero-arg factory function returning a runnable agent, generate a small `dock_entry.py` wrapper and point `agent.yaml` `entry` at it without calling a coding agent.
- **Import hardening (`src/dock/bring.py`, `src/dock/repositories.py`, `web/src/components/repository.tsx`):**
  - *500+ file repos:* When a folder or Git repo exceeds `MAX_FILES`, scan subdirectories for candidate agent folders (`agent.yaml`, `langgraph.json`, `pyproject.toml`, `*.py` with framework imports) and return them so the UI lets the user pick the subfolder directly.
  - *Settings-class keys:* Detect `pydantic_settings.BaseSettings` / `os.getenv` / `Field(alias=...)` uppercase attributes in AST scan (`bring.py`) and add them to `agent.yaml` `env`.
  - *Long secret stand-ins:* When generating dummy stand-in values during load/inspection (`_dock_stand_ins.py`), match common length/prefix expectations (e.g. 40+ char tokens) so validators checking `len(key) >= 32` pass load-time checks.
  - *Folders with spaces:* Quote/escape folder paths properly in `bring.py`, `linked.py`, `fence.py`, and CLI helpers, with regression tests using a folder named `"my agent folder"`.

### Phase 4 — Model Swapping & Docker-Free Agentry Desktop Add-on (Items 6 & 8)
- **Phase 4a — Model Swapping (`src/dock/swaps.py`, `src/dock/translating.py`, `src/dock/worker/_dock_graph_view.py`, `web/src/components/graph-view.tsx`):**
  - Expand `IN_CODE` and env-var model substitution (`names_model`) to LangGraph, CrewAI, and Pydantic AI (not just ADK and OpenAI Agents SDK).
  - Surface the actual answering model (`swap` target or runtime model) alongside/over the code model on the Graph view so users see what really ran.
  - Preserve Gemini 3 tool-call thought signatures (`thought_signature` / `extra_content`) across tool-call round-trips in `translating.py` / `_dock_translate.py`.
- **Phase 4b — Docker-Free Native Agent dock Add-on in Agentry Desktop (`agentry-web/desktop/native-dock.mjs`, `desktop/main.mjs`, `src/ui/plugins/InstallAddons.tsx`):**
  - Mirror `desktop/hosted-sandboxes.mjs`: supervise a local `agent-dock` process (using `uv` / Python 3.14 or a configured local install) on a free loopback port (`8790`+), store `DOCK_TOKEN` in Electron `safeStorage` (`secrets`), persist `dockPort` and `dockEnabled` in `settings.mjs`, health-check `/healthz`, auto-resume on app start, and register/update it with the local Agentry API via `/agents/addons`.
  - Expose a clean toggle/status ("Install / Start / Stop" without requiring Docker) under Plugins → Add-ons alongside the existing Docker path.

## Left to the Builder (Calls Made)

- Exact file-size cap for non-git command undo snapshots (proposed: 20 MB total / 2 MB per file, skipping binary/build dirs).
- Exact list of `google.cloud.*` modules to seed in `known_modules.txt` (top 15 common GCP SDKs).
- Exact IPC channel names in `agentry-web/desktop/` (mirroring `hosted-sandboxes.mjs` conventions).
