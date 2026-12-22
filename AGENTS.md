# Notes for coding agents

Read `README.md` and `docs/architecture.md` first. This file holds only what they do not say.
Open work is in `docs/backlog.md`; finished items are removed from it. Where it is going, and what to build first, is in
`docs/design/core.md`.

## Layout

- `src/dock/`: the service. `agents.py` reads `agent.yaml`, `server.py` has the routes, `executor.py`
  turns A2A requests into runs, `ledger.py` remembers message ids, `process.py` starts and stops agent
  processes, `studio.py` has the routes for looking into and changing agents, `files.py` is the only code that
  touches an agent's files for them, `starters.py` has what writing a new agent needs.
- `src/dock/kinds/`: one entry for each kind of agent. No other code of the service or the page asks which kind an agent is.
  How a process talks to the service is in `docs/design/contract.md`; keep it, `PROTOCOL` and the adapters together.
- `src/dock/system/`: everything that differs between Linux and Windows. Put new differences there, not in `if`s elsewhere.
- `src/dock/page/`: the web page. Plain ES modules, no build step and no outside resources. The content
  policy is strict: no inline styles or scripts, and text from agents goes in as text, never as HTML.
- `src/dock/worker/`: runs inside an agent's process, in the agent's own environment. It may import only
  the standard library and the agent's framework, never `dock`.
- `agents/`: the examples. `plugin/`: the DeepSeek Harness plugin for Agentry (TypeScript).

## Commands

```sh
uv sync
uv run pytest
cd plugin && pnpm install --ignore-workspace && pnpm typecheck && pnpm test   # needs the uv sync above
```

## Rules

- No AI attribution in commits, code or docs. The commit identity comes from git config.
- Work on `develop`. Push only when asked.
- Dependencies are pinned to exact versions. The service must not depend on `crewai`.
- The person sees one plain sentence for a problem. The trace goes to the log.
- Every route in `studio.py` that writes goes through its editing check (`DOCK_EDIT`, JSON, Origin).
- Nothing may send a user's data anywhere except where the agent's own code sends it. Keep CrewAI's
  telemetry, tracing and `.env` loading off (`QUIET` in `kinds/crewai.py`).
- `README.md` and `docs/` are for people who use agent-dock: plain English, no history, no design notes.
  Designs go in `docs/design/`. Update the docs with each change in behaviour, and run the examples you touch.

## Must not change without changing `plugin/` too

- The A2A shapes `plugin/src/client.ts` reads: task first, `metadata.step`, `append`, `metadata.usage`.
- `metadata.messages`, `metadata.history`, `metadata.model`, and that a known message id never runs again.
- `GET /agents`, `GET /agents/<id>/contexts/<contextId>`.
- The exact text "This conversation is busy with an earlier message": the plugin compares it.

## Tests

- Few, and only for real behaviour. No real model and no network calls to one: write a small graph or crew
  with a fake model (`tests/helpers.py`).
- They must pass on Linux and Windows. `.github/workflows/tests.yml` runs both.
- `test_contract.py` runs the same tests on every kind of agent. A new kind adds its sample to `samples.py`.
- They run in parallel and start real services on free ports. The first run installs the packages of the
  examples.
