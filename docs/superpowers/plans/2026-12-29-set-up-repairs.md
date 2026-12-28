# Set up that repairs itself: plan

**Goal:** Set up repairs an agent that does not load, in the copy of the coding agent, within limits.
**Architecture:** A new module `src/dock/mending.py` holds one job per agent in memory. It uses the `Inspector` (load the agent), the `Helper` (the copy, `check`, `changes`) and
`Ways.talk` (send a message from the service, as `Team.ask` in `team.py` does). The page polls the job.
**Spec:** `docs/superpowers/specs/2026-12-29-set-up-repairs-design.md`

## Global constraints

- No AI attribution in commits. Commit with `git -c user.name=fakhrulfaiz -c user.email=fakhrulfaiz2003@gmail.com commit`. No push, no merge.
- Tests use the stand-in `tests/fake_acp.py`, never a real model or program. Few tests, each for behaviour that matters.
- Style of the repo: short plain comments, long lines are fine, plain English words in the UI, little text, no white borders, blue only for the main button.
- Do not touch `~/code/agent-dock`, `~/agent-dock`, ports 8790, 8791, 8444, 8445. Work only in `~/code/agent-dock-repair`.
- Never print a token or key.

## Review focus (each has a test below)

1. The page is closed while it repairs: the job goes on.
2. The same problem comes back: it stops at once, not after 3 tries.
3. The limit is reached in the middle of a try: that try is stopped.
4. The agent is deleted, or the service ends, while it repairs: nothing is left running.
5. A person already uses Ask for this agent: 409 with a plain sentence, their conversation is not touched.

## Task 1: the job (`src/dock/mending.py`, `tests/test_mending.py`, routes in `studio.py`)

`class Mender` with `start(agent, money: float, repair: bool = True) -> dict`, `state(agent_id) -> dict | None`, `async stop(agent_id)`, `async close()`.

`state` for the page:
`{"doing": "loading" | "repairing" | None, "round": int, "most": 3, "end": None | "ready" | "repaired" | "failed" | "stopped", "why": str, "problem": str, "where": {...} | None, "files": [paths], "cost": float | None}`

Constants: `MOST = 3`, `MONEY = 0.10`.

Routes: `POST /agents/{id}/set-up` body `{"money": 0.1, "repair": true}` (both optional; money must be a finite number from 0 to 100, otherwise 400), `GET` gives `{"job": state or null}`,
`DELETE` stops. A second POST while it runs: 409. Only with `DOCK_EDIT` (as `self.writes` does for the others). Without a mark in `waiting` it works as well (load, and repair when that fails).

- Loading is `inspector.look(agent, fresh=True)`. `ok` or `needs` gives `ready`.
- One round: a new conversation id `set-up-<hex>`, sent as `Team.ask` sends (`ATTENDED: False`, so that nothing waits for a person who is not there). Then `helper.check(agent)`.
  `ok` or `needs` gives `repaired`, with the paths of `helper.changes(agent)`.
- "The same problem" compares `problem` with all problems seen in this job.
- The cost of a round: what the run told (`Run.whole`), in US dollars; look at the run about once a second and stop it (`ways.stopped`) when the job is over `money`.
- `delete` in `studio.py` stops the job first; so does the end of the service.

Tests (the stand-in does what the message says, but this message comes from the job: give the stand-in a way to be scripted, for example a file `../script` beside its folder with one
command per prompt; check how it finds other files there):
- a broken agent, script `write graph.py <good text>`: ends `repaired`, the agent's own `graph.py` is unchanged, `GET /agents` still says `new`; after `/ask/save` and `POST set-up {"repair": false}` it is `ready` and answers.
- a good agent: `ready`, and the stand-in was never started.
- the script changes something that does not help: `failed`, 2 rounds at most, and `why` says the same problem came back.
- the script spends 0.2 and hangs: stopped, `why` names the limit.
- only values are missing: `ready` without a round.
- deleting while a round hangs works, and no run is left.
- a request in Ask is under way: 409.

Commit.

## Task 2: the page (`web/src/components/set-up.tsx`, `web/src/lib/dock.ts`, `types.ts`, built page)

- **Set up** and **Try again** POST the job; poll it each second while `doing` is set, also after a reload of the page (ask once when an agent with state `new` is opened). Refresh the agents at the end.
- `loading`: "Installing its packages and loading it…". `repairing`: "Repairing it, try 1 of 3…", the problem small below it, the cost so far when known, **Stop** and a link **Watch** that opens Ask.
- `repaired`: "It works now", "2 files changed · $0.02", **See changes** (opens Ask, which shows them) and **Save** (blue). Save sends what `/ask/changes` shows to `/ask/save`, then POST with `repair: false`.
- `failed`, `stopped`: the problem, `why` small below it, **Repair** and **Try again** as now.
- Before Set up, below the button, small: "Stops at $ [0.10]" for the repair, kept in the browser as other choices are.
- Checks: `npx prettier --write`, `npx tsc -b --noEmit`, `npx eslint src`, `npx vite build` (the built page in `src/dock/page/` is committed).

Commit.

## Task 3: words

`docs/admin-page.md` (section on code you already have), `docs/security.md` if a sentence is no longer true, `docs/backlog.md` for anything left out, `README.md` only if it describes Set up. Commit.
