# Notes for coding agents

Read `README.md` and `docs/architecture.md` first. This file holds only what they do not say.
Open work is in `docs/backlog.md`; finished items are removed from it. Where it is going, and what to build first, is in
`docs/design/core.md`.

## Layout

- `src/dock/`: the service. `agents.py` reads `agent.yaml`, `server.py` has the routes, `executor.py`
  turns A2A requests into runs, `ledger.py` remembers message ids, `process.py` starts and stops agent
  processes, `studio.py` has the routes for looking into and changing agents, `files.py` is the only code that
  touches an agent's files for them, `starters.py` has what writing a new agent needs. `templates/` has a folder for each architecture and framework, see `docs/design/templates.md`.
- `src/dock/kinds/`: one entry for each kind of agent. No other code of the service or the page asks which kind an agent is.
  How a process talks to the service is in `docs/design/contract.md`; keep it, `PROTOCOL` and the adapters together.
- `kinds/a2a.py` with `worker/_dock_a2a.py` passes messages on to an agent that runs somewhere else; `worker/_dock_card.py` reads its description.
- `worker/_dock_points.py` keeps what was there before each step, for frameworks that keep only the end of a run. See `docs/run-again.md` and `again` in `docs/design/contract.md`.
- `messages.py` checks what programs in other languages send (`kinds/program.py`). Their guide is `docs/any-language.md`, their helper files `starters/dock.mjs` and `starters/dock.go`.
- `web/src/lib/editor.ts` is the code editor (CodeMirror). It stays in a shadow root, as the content policy refuses its styles in the page, and is imported only by `code-editor.tsx`, so
  other parts of the page do not load it. What it knows about an agent comes from `lib/insight.ts`.
- `src/dock/edit/`: changes made on the picture, as new Python text. One editor for each kind that has one. See `docs/design/editing.md`.
- `programs.py` installs coding agents from npm when a person asks, and `signing.py` starts their own sign-in; their pinned versions are in `kinds/acp.py`.
- `kinds/trimming.py` has how each coding agent starts in Ask without what the person added to it.
- `folders.py` lists the folders of the computer, for the forms that ask for one.
- `keys.py` has the keys of agents. Read one only with `keys.value(name)`, never from `os.environ`.
- `makers.py` knows whose key a name is, and asks that provider whether it accepts it when a person presses **Check**.
- `connections.py` passes an agent's requests on to its model, with the real key, and counts the tokens. Never save or log what is in them. See `docs/design/model-connections.md`.
- `limits.py` has how long an agent may work and how many tokens and how much money it may use, `prices.py` what models cost. See `docs/limits.md`.
- `Dockerfile`, `compose.yaml` and `docs/docker.md` belong together; `tests/test_docker.py` tries them, only with `DOCK_TEST_IMAGE`.
- `packing.py` makes an image of agents (`dock build`) and writes one for other servers (`dock export`), `traces.py` sends finished runs to `DOCK_TRACES_URL`, without words unless asked.
- `versions.py` keeps the code of agents after each change, `trials.py` tries an agent or a change in a copy, `cases.py` reads `tests.yaml` and says what was wrong, `judge.py` asks a model about a reply when a test wants it. See `docs/design/repair.md`.
- `attachments.py` has the files of messages and those agents give: limits, types, where they are kept. See `docs/design/files.md`. An agent that gives a file waits for
  an answer, so whatever runs one (`executor.py`, `trials.py`, `cli.py`) has to give it.
- `pages.py` reads what a web page may see and do (`shows`, `page_tools`); `ways.py` has the ways in for apps beside A2A (plain JSON, AG-UI), `tells.py` calls them when a message is done, `apps.py` their tokens, `forms.py` what an agent `takes` and `returns`. See `docs/design/ways.md`. A new route is closed to app tokens until `apps.may` allows it.
- `addon.py` makes every agent a step in Agentry's workflows, on top of `ways.py`. The contract is Agentry's (`docs/add-ons.md` there).
- `past.py` looks through the runs of an agent (search, filters, totals), with a connection of its own that only reads. What it needs of every run is in `KEPT` in `ledger.py`, filled when a run ends;
  a new way in for messages gives its name to `came_from`, and `web/src/lib/runs.ts` has the words for it.
- `backup.py` writes everything into one file and puts it back (`dock backup`, `dock restore`). A new file or folder in the state folder that can be made again goes into its `AGAIN`.
- `sandbox.py` runs agents in a sandbox of Agentry Sandbox (another repository); `worker/_dock_there.py` is our helper inside it. See `docs/design/sandbox.md`.
- `team.py` lets agents ask other agents, on the same path as tools of MCP servers.
- `servers.py` connects to the MCP servers of agents; `Work` in `executor.py` is a run that waits for a yes. See `docs/design/tools.md`.
- `helper.py` lets a coding agent change a copy of an agent, `connect.py` is the MCP server, `knowledge.py` reads our skills (`src/dock/skills/`) and the
  official documentation, `bring.py` makes an agent from a folder, `repositories.py` gets one from a Git address to look at first, `newer.py` compares it with a later commit. See `docs/design/helping.md`. A change in how agents are made goes into the skills too.
- `src/dock/system/`: everything that differs between Linux and Windows. Put new differences there, not in `if`s elsewhere.
- `web/`: the web page (React, TypeScript, Vite, shadcn/ui, React Flow). `pnpm build` writes it to `src/dock/page/`, which is in the
  repository, so users need no Node: build and commit both together, and never edit `src/dock/page/` by hand. No outside resources. The
  content policy is strict: React's `style` is fine, inline scripts and a `<style>` element made by a script are not. Text from agents is
  never HTML; replies are drawn as Markdown, without pictures. `src/components/ui/` comes from `pnpm dlx shadcn add`. What lives longer
  than a screen (agents, conversations, unsaved files) is in `src/lib/dock.ts` and `src/lib/chat.ts`, outside React.
- `src/dock/worker/`: runs inside an agent's process, in the agent's own environment. It may import only
  the standard library and the agent's framework, never `dock`.
- `agents/`: the examples. `examples/web-page/`: a page that talks to an agent over AG-UI. `plugin/`: the DeepSeek Harness plugin for Agentry (TypeScript).

## Commands

```sh
uv sync
uv run pytest
uv run start.py dev   # the service and the page, both follow changes in the code; without `dev`, as people use it
cd web && pnpm install --ignore-workspace && pnpm lint && pnpm build   # `pnpm dev` uses the service at DOCK_URL (default: port 8790)
cd plugin && pnpm install --ignore-workspace && pnpm typecheck && pnpm test   # needs the uv sync above
```

## Rules

- No AI attribution in commits, code or docs. The commit identity comes from git config.
- Work on `develop`. Push only when asked.
- Do a thing for all that are alike, or write down what is left. When something is made for one coding agent, look at all of them (Claude, Codex,
  OpenCode, Antigravity CLI, Pi); for one framework, at all kinds; for Linux, at Windows; for the page, at `agent.yaml`, the API and the plugin.
  What is not done in the same change goes into "Not the same everywhere yet" in `docs/backlog.md`, in the same commit. Say in the
  report which ones are done, which are in the backlog, and which were not tried.
- Dependencies are pinned to exact versions. The service must not depend on `crewai`.
- The person sees one plain sentence for a problem. The trace goes to the log.
- Every route in `studio.py` that writes goes through its editing check (`DOCK_EDIT`, JSON, Origin).
- Nothing may send a user's data anywhere except where the agent's own code sends it, the provider of its `connection`, the provider of the `judge` of an agent for tests in which a person wrote `judge` (message, reply and that sentence only), the provider of a key when a person presses **Check**, the Git address a person asks for, or the address in `DOCK_TRACES_URL`. Keep CrewAI's
  telemetry, tracing and `.env` loading off (`QUIET` in `kinds/crewai.py`), and the tracing of the OpenAI Agents SDK (`kinds/openai_agents.py`).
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
