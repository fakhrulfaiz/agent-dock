# Safe to leave running, repair, and ways in for apps

For agentic workers: work through the boxes in order, in this worktree, with a failing test before each piece of code (superpowers:test-driven-development).
Commit after each numbered part, when its tests pass. Do not push. AGENTS.md holds. Merge `develop` in before each commit to it: another session works there too.

**Goal:** agent-dock can run on a server without anybody watching, a failed run can be repaired and proven, and apps can use more than text.

**Decisions**
- Limits are in `agent.yaml`: `limits: {minutes: 10, tokens: 200000}`. Minutes are for one message, tokens for one day. `DOCK_RUN_MINUTES` and `DOCK_DAY_TOKENS`
  are for agents without their own. No limit by default, as today. Compose sets both.
- With a connection, each request to the model is checked and reserved before it is passed on. Without one, only the next message can be refused, and the page says so.
- A refused request gets 403, as libraries try 429 again. The person sees one plain sentence.
- One image, one container, SQLite, `/data` and `/agents`. No Node and no coding agents in it. Editing is off.
- A version is a copy of the agent's files, made when a message meets files that changed. Going back makes a new version.
- Repair is **Ask** with a first message that the person can read and change before it is sent. That is the first yes; Save is the second.
- A try runs in a conversation of its own that is thrown away. Tools that ask first are not used in it.
- Saved tests are `tests.yaml` in the agent's folder. A check is "ends well" and, if given, words that must or must not be in the reply.
- What went in and out of steps is kept only with `record: true`.
- AG-UI is written from our own events, not by a framework's connector. Nothing of the state or of tool arguments goes out unless `shows` names it.
- An app token opens only talking to its agents. It is stored as a hash.

## 1. Limits
- [x] `src/dock/limits.py`: `Limits(minutes, tokens)`, `read(value)`, `Book` (SQLite: agent, day, tokens; `used`, `add`, `forget`), `Budget.reserve/settle`
- [x] `agents.py`, `config.py`: read them; `connections.py`: refuse before passing on; `executor.py`: stop after minutes, refuse a message when the day is used up
- [x] Settings on the page, with what was used today and how it is checked; `look` gives it
- [x] Docs, skills, tests: loop is refused at its next call; two calls at once; each kind stops on time (`test_contract.py`)

## 2. Docker
- [x] `Dockerfile`, `compose.yaml`, `.dockerignore`; packages of agents under `/data`, not in the agents folder; not root; amd64 and arm64
- [x] Copy of a database before its tables change
- [x] A real test: start, no token, message, update keeps everything, backup and restore, stop in the middle of a run. A job in CI
- [x] `docs/docker.md`, with a schedule started by the computer's timer, for Linux and Windows

## 3. Repair
- [x] Versions: `src/dock/versions.py`, `runs.version`, list, compare, go back
- [x] Try: one message against the agent or its changed copy, with the old reply beside the new
- [x] Repair and "This is wrong" on a run; the first message of Ask with what happened
- [x] Saved tests: keep a run, run all, on the page, `dock test`, and for coding agents over MCP
- [ ] (after the other session's change of the adapters is merged) `record: true`: what went in and out of steps, and deleting it

## 4. Ways in for apps
- [x] App tokens
- [x] JSON in and out: `takes`, `returns`, `POST /agents/<id>/invoke`, data parts of A2A
- [x] AG-UI: `POST /agents/<id>/ag-ui`, with a sample page
- [x] The result of a run whose connection was lost

## 5. End
- [ ] All tests, the page clicked through, docs, backlog (what is not the same everywhere, what was not tried), report to the user
