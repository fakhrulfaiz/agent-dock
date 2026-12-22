# Part 1: the contract and Python functions. Plan

**Goal:** LangGraph, CrewAI and plain Python functions behind one contract, with one set of tests.
**Spec:** [core.md](core.md), part 1, and [contract.md](contract.md).

**Constraints:** A2A shapes, `GET /agents` and `inside` keep their fields (more may be added). The plugin and its tests stay as they
are. Platform differences only in `src/dock/system`. No new dependency. No model calls. `dock serve --until-input-ends` stays.

## 1. Registry, protocol version and abilities

Create `src/dock/kinds/__init__.py`, `langgraph.py`, `crewai.py`. Change `agents.py`, `process.py`, `starters.py`, `studio.py`,
`server.py`, `config.py`, the worker and both adapters, `page/app.js`, `page/new.js`. Tests: `tests/samples.py`, `tests/test_contract.py`.

- `Kind(name, adapter, file, starters, shared, input_label, output, check(agent), environment(storage))`; `KINDS`, `DEFAULT`, `Starter`.
- `Agent.kind -> Kind` replaces `own_process`. `config.allowed_variable` moves there so that `kinds` does not import `agents`.
- `load` carries `protocol` and `adapter`; `loaded` carries `protocol` and `abilities`; `inside` gets `abilities`.
- `GET /agents` gets `kinds` and `starters`; the page takes every name of a kind from there.
- [ ] Shared tests, for each kind: loads and says its abilities; a broken agent; two conversations at once; a failed run and the
      next one; Stop leaves other work alone; a crash and the next message; a restart and a repeated message.
- [ ] Move the code. Old tests pass.

## 2. Python functions

Create `kinds/python.py`, `worker/_dock_python.py`, `starters/agent.py`, `agents/shopping-list/`. Change `ledger.py`, `executor.py`.

- `Ledger.remember(context, entries)`, `Ledger.conversation(context, exchanges=50)`, and `finish(..., said=None)` in the same transaction.
- `context`: `history` (`role`, `content`), `model`, `conversation_id`, `step(name)`.
- [ ] Tests: `def`, `async def`, both kinds of generators; history over a restart without failed and stopped messages; history beyond
      200 runs and 4,000 characters; a wrong function and a wrong result are explained.

## 3. Page and documents

- [ ] No picture: the Graph tab says so. Form: Python function. Looked at in a browser.
- [ ] `docs/python-agents.md`, and every document that names the two old kinds. The backlog loses the item. This plan is removed.

## Most likely to bite

1. A function that returns nothing or a dict: one clear sentence, not an empty reply.
2. `print` in a function: goes to the log, never into the protocol.
3. A client's own `history` with the first message: kept for later messages too.
4. A stream that breaks in the middle: failed, and not remembered.
5. The service is updated while it runs: a process of the new version says "Restart agent-dock", not a stack trace.
