# Repair, tests and versions

How a failed run becomes a change that is proven. For people who use it: [tests.md](../tests.md).

## Rules

- Two yeses of a person: **Ask** sends what happened to the coding agent, **Save** changes the agent. Nothing is repaired or saved by itself.
- What happened in a run is data for the coding agent. The request says so, and puts it between marks. Text from outside can still try to give orders, so a person
  reads the request and the change.
- `studio.repair` only writes the text (`trials.report`) and remembers the run in the helper's `about.json`, so a change can be tried with the same message later.

## A try (`trials.py`)

- It gets a copy of the folder with the changes, a process and a conversation of its own, and all three are removed afterwards. It is no run in the ledger.
- What limits it comes from the saved agent: `limits`, the day's tokens and the keys. A change that asks for a new variable is refused, as nobody said yes to it.
- Packages come from the saved agent, or from the helper's copy when `pyproject.toml` changed.
- Tools of MCP servers with `asks` are answered with "only a try". A person's yes was for one use, not for all later tries.
- What came before in the conversation is given as text (`trials.earlier`), as the state of the old conversation belongs to the old code.
- One try at a time for each agent, kept in memory only.

## Tests (`cases.py`)

`tests.yaml` and the folder `test-files` belong to the agent's folder but are no code: changing them makes no new version and restarts nothing. Adding one appends to the file, so comments stay.
Words are compared, no model judges a reply. That would cost money and could be wrong in its own way.

## Versions (`versions.py`)

One SQLite file for each agent. A version is written when a message or a change meets files that differ from the latest one, so changes from an editor are found too.
Going back goes through the same check as saving a change of a coding agent: the page sends the version it saw.
