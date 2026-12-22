# Cost and Context of Coding Agents Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show what each run of a coding agent cost and how full its conversation is, when its program reports it.

**Architecture:** The ACP adapter turns `usage_update` into a new contract event `spent`, with the cost of this run as the difference to a total it stores per session. The executor keeps
the latest `spent` of a run, stores it in the ledger however the run ends, and sends it as `metadata.spent`. The page shows it under a reply and in Runs.

**Tech Stack:** Python 3.12 standard library, SQLite, pytest; React, TypeScript, Vite.

**Spec:** `docs/design/coding-agent-cost.md`

## Global Constraints

- No AI attribution in commits, code or docs. Work on `develop`. Do not push.
- `src/dock/worker/` imports only the standard library, never `dock`.
- No new dependency. No code outside `kinds/` and the adapters asks which kind an agent is.
- `plugin/` is not changed. `metadata.usage` keeps exactly its three fields.
- Never show an amount the program did not report. Zero that was reported is shown.
- Tests use no real model and pass on Linux and Windows.
- `web/` and the built `src/dock/page/` are committed together. Never edit `src/dock/page/` by hand.
- Docs: plain English, no history, no design notes.
- Commit only the files of the task: `.gitignore`, `docs/backlog.md`, `PRODUCT.md` and `docs/design/model-connections.md` have unrelated changes.

## Review Focus

1. A conversation from before this change: its first run shows no cost, not the total of all earlier runs. (Task 1)
2. The service restarts between two messages: the second run costs only its own part. (Task 1)
3. The program reports nonsense (text, negative, `NaN`, `size` 0): the run completes and shows nothing for it. (Task 1)
4. A run is stopped or fails after money was spent: it shows that cost, and the next run does not include it. (Task 2)
5. A currency that is not a currency code, such as `credits`: the page shows `3 credits` and does not break. (Task 3)

---

### Task 1: The adapter reports what a run cost

**Files:**
- Modify: `src/dock/worker/_dock_acp.py`, `tests/fake_acp.py`, `docs/design/contract.md`
- Test: `tests/test_acp_cost.py` (new)

**Interfaces:**
- Produces the event `{"type": "spent", "cost": {"amount": float, "currency": str} | None, "context": {"used": int, "size": int} | None}`. `cost` is for this run so far; each event replaces the one before it.
- Produces in `_dock_acp.py`: `def reported(update: dict) -> tuple[dict | None, dict | None]` (checked total cost, context), and
  `def spend(self, session: str, total: dict | None) -> float | None` on `Adapter` (stores the total, returns the difference or None).

- [ ] **Step 1: Teach the fake program to spend.** In `tests/fake_acp.py`, a message `spend <amount> [then]` adds `<amount>` to a total kept in the file `../costs/<session>`, so it survives a
  restart, and sends `update(session, "usage_update", used=340, size=1000, cost={"amount": total, "currency": "USD"})`. `then` is one of: nothing (says `spent`), `boom` (the error of
  `boom`), `hang` (waits like `hang`, and only after it was stopped adds the amount and sends the update), `ask` (one `ask(...)` before it adds the amount and sends the update). `spend reset` sets the total to 0.1 and sends it. `spend odd` sends four
  updates: `cost="much"`, `cost={"amount": -1, "currency": "USD"}`, `cost={"amount": float("nan"), "currency": "USD"}`, each with `used=1, size=0`, and one with `used="x", size=None` and no cost.

- [ ] **Step 2: Write the failing tests** of the adapter alone: import `_dock_acp` from `src/dock/worker` through `sys.path`, make `Adapter.__new__(Adapter)` with an in-memory `db`
  created by a new function `prepare(db)` (creates or upgrades the table `sessions`).

```python
def test_a_run_costs_the_difference():
    adapter = adapter_with(new="s")                      # a session made now: total 0
    assert adapter.spend("s", usd(0.5)) == 0.5
    assert adapter.spend("s", usd(0.75)) == 0.25
    assert adapter.spend("s", usd(0.75)) == 0
    assert adapter.spend("s", usd(0.1)) is None          # it went down: a new start
    assert adapter.spend("s", usd(0.3)) == pytest.approx(0.2)
    assert adapter.spend("s", {"amount": 9, "currency": "EUR"}) is None
    assert adapter.spend("s", None) is None              # stores nothing
    assert adapter.spend("s", {"amount": 10, "currency": "EUR"}) == 1

def test_a_session_from_before_has_no_start():
    db = old_database("s")                               # sessions (context, session) with one row
    prepare(db); prepare(db)                             # twice does no harm
    assert with_db(db).spend("s", usd(5)) is None
    assert with_db(db).spend("s", usd(6)) == 1

def test_only_sensible_numbers_count():
    ok = {"used": 340, "size": 1000, "cost": {"amount": 0, "currency": "USD"}}
    assert reported(ok) == ({"amount": 0.0, "currency": "USD"}, {"used": 340, "size": 1000})
    for cost in ("much", None, {}, {"amount": -1, "currency": "USD"}, {"amount": float("nan"), "currency": "USD"},
                 {"amount": True, "currency": "USD"}, {"amount": 1, "currency": ""}, {"amount": 1, "currency": "x" * 21}):
        assert reported({**ok, "cost": cost})[0] is None
    for used, size in ((1, 0), ("x", None), (-1, 10), (True, 10)):
        assert reported({**ok, "used": used, "size": size})[1] is None
```

- [ ] **Step 3: Run them.** `uv run pytest tests/test_acp_cost.py -v`. Expected: FAIL, `cannot import name 'prepare'`.

- [ ] **Step 4: Implement.**
  - `prepare(db)`: today's `CREATE TABLE`, then adds the columns `cost REAL` and `currency TEXT` when they are missing. `load` calls it.
  - `session()` stores a new session with `cost` 0 and `currency` NULL. NULL cost means "no start known"; a NULL currency with a cost accepts any currency.
  - `spend` rounds the difference to 9 places, so 0.75 - 0.5 has no float dust.
  - In `follow`, a local running sum starts as None for each run. `usage_update` calls `reported`, then `spend`, adds a difference that is not None to the sum, and emits `spent`. An update where
    both results are None emits nothing.
  - The loop in `follow` that waits for the end after Stop handles `usage_update` in the same way, so the next run does not include that cost.

- [ ] **Step 5: Run again.** Expected: PASS. Then `uv run pytest tests/test_acp.py tests/test_contract.py`: PASS.

- [ ] **Step 6: Add `spent` to the table "Events of a run"** in `docs/design/contract.md`, with its fields as above and "replaces the one before it".

- [ ] **Step 7: Commit** `feat: the adapter of coding agents reports the cost of a run and how full the conversation is`, with `docs/design/coding-agent-cost.md` and this plan.

### Task 2: The service keeps it for every run

**Files:**
- Modify: `src/dock/executor.py`, `src/dock/ledger.py`, `docs/use-from-your-app.md`
- Test: `tests/test_acp_cost.py`

**Interfaces:**
- Consumes: the event `spent` of Task 1.
- Produces: `metadata.spent` with `cost` and `context` on the status that ends a run (completed, input required, failed); the key `spent` (that object or null) in each run of
  `GET /agents/<id>/runs`, `/runs/<run>` and in the runs of one conversation. `Ledger.finish(..., spent: dict | None = None)`. `Run.spent: dict | None`.

- [ ] **Step 1: Write the failing tests** with the fixture style of `coding` in `tests/test_acp.py` (move it to `tests/conftest.py` if both files need it).

```python
def test_cost_of_each_run_through_the_service(coding):
    # send "spend 0.5", then "spend 0.25" in conversation c; restart the service; "spend 1"
    assert costs() == [0.5, 0.25, 1]                     # oldest first, from GET /agents/repo/runs
    assert end["metadata"]["spent"] == {"cost": {"amount": 1, "currency": "USD"}, "context": {"used": 340, "size": 1000}}
    assert set(end["metadata"]["usage"]) == {"input_tokens", "output_tokens", "cached_tokens"}

def test_failed_stopped_and_asking_runs_keep_their_cost(coding):
    # "spend 0.5 boom" fails; "spend 0.25 hang" is stopped once it runs; "spend 1 ask", answered "yes"; "spend 2"
    assert results() == [("failed", 0.5), ("cancelled", 0.25), ("input_required", None), ("completed", 1), ("completed", 2)]

def test_nonsense_and_silence_show_nothing(coding):
    # "spend odd" and then "hi"
    assert [run["spent"] for run in runs()] == [None, None]
```

- [ ] **Step 2: Run them.** `uv run pytest tests/test_acp_cost.py -v`. Expected: the three new ones FAIL with `KeyError: 'spent'`.

- [ ] **Step 3: Implement.**
  - `ledger.py`: `spent` joins `DETAILS`, is written by `finish`, decoded by `opened`, selected by `history`, and set to NULL with the other details of old runs.
  - `executor.py`, in the loop of `_run`: take `spent` **before** the check for `run.cancelled`, then go on to the next event only when the run is not cancelled. Otherwise a stopped run waits for ever.
  - `Run.events` keeps the queue. `cancel()`, after `run.worker.cancel`, empties it without waiting and takes any `spent` in it, before `ledger.finish`.
  - All four calls of `ledger.finish` pass `run.spent`. The metadata of the three ends gets `spent` when it is not None.

- [ ] **Step 4: Run again**, then everything: `uv run pytest`. Expected: PASS. In `plugin/`: `pnpm typecheck && pnpm test`. Expected: PASS with no change there.

- [ ] **Step 5: Describe `metadata.spent`** after `metadata.usage` in `docs/use-from-your-app.md`: its fields, that `cost` is for this run, and that each can be missing.

- [ ] **Step 6: Commit** `feat: each run keeps what it cost, also when it failed or was stopped`.

### Task 3: The page shows it

**Files:**
- Modify: `web/src/lib/types.ts`, `web/src/lib/format.ts`, `web/src/lib/chat.ts`, `web/src/components/chat-view.tsx`, `web/src/components/runs-tab.tsx`, `src/dock/page/` (built)
- Modify: `docs/admin-page.md`, `docs/coding-agents.md`, `docs/backlog.md`

**Interfaces:**
- Consumes: `metadata.spent` and the key `spent` of runs, from Task 2.
- Produces: `type Spent = { cost: { amount: number; currency: string } | null; context: { used: number; size: number } | null }` in `types.ts`; `spent: Spent | null` on `PastRun`; `spent?: Spent | null` on
  `Turn`; `export function money(cost: { amount: number; currency: string }): string` in `format.ts`.

- [ ] **Step 1: Write `money`.** `Intl.NumberFormat` with `style: "currency"`, 2 decimals, but 4 when the amount is above 0 and below 0.01. When the currency is not a code, `Intl` throws: then
  `${amount} ${currency}`. Results in an English browser: 0 → `$0.00`, 0.0234 → `$0.02`, 0.0042 → `$0.0042`, 3 `credits` → `3 credits`. A positive amount that would round to zero shows `<$0.0001`.

- [ ] **Step 2: Fill `turn.spent`** where `turn.usage` is set: at the end of a stream, and in `turnOf` for a conversation that is opened again.

- [ ] **Step 3: Show it.** In `chat-view.tsx` after the tokens: ` · ${money(cost)}`, then ` · context ${n}% full` with `n` = `used / size` in whole percent, at most 100. In `runs-tab.tsx` a column
  "Cost" after "Tokens", made like the one for tokens: only when some run has a cost, and `–` for the others.

- [ ] **Step 4: Check and build.** `cd web && pnpm install --ignore-workspace && pnpm lint && pnpm build`. Expected: no errors. `uv run pytest`: PASS, as a test compares the built page.

- [ ] **Step 5: Look at it.** Start the service on a free port with the fake program on the `PATH` (`fake_programs` in `tests/samples.py`) and a temporary agents folder. Send `spend 0.0234`, `spend 0`, `hi`. In the
  browser, light and dark, wide and narrow: `$0.02`, `$0.00`, and no cost for the third; `context 34% full` on the first two; the column in Runs; the same after opening the conversation again from Runs. No errors in the console.

- [ ] **Step 6: Docs.** `admin-page.md`: cost and context in "Chat", cost in "Runs". `coding-agents.md`: what the numbers mean, that they come from the program and not from agent-dock, and that under a
  subscription the amount can be zero or an estimate and is not a bill. `backlog.md`: remove the row "Cost and context of coding agents"; commit only that part of the file if its other changes are not committed yet.

- [ ] **Step 7: Commit** `feat: the page shows what a run of a coding agent cost and how full its conversation is`.

### Task 4: One real run

Only with the person's yes, as it can cost money.

- [ ] **Step 1:** Send one short message to a real OpenCode agent. Compare the cost on the page with what OpenCode itself says for that session.
- [ ] **Step 2:** If it does not match, stop and correct the spec before the code. If it does, set the status in the spec to "built", remove "not seen in a live run", and commit `docs: the cost of coding agents is built`.
