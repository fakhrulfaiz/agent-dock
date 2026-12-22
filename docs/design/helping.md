# Help from coding agents

For people who build agent-dock. What a person can do is in [the web page](../admin-page.md#ask-a-coding-agent) and in
[Connect a coding agent](../connect-a-coding-agent.md).

## Inside: Ask

- A coding agent never works on the agent itself. `helper.py` copies the agent's files to `state/ask/<id>/work`, and the person saves the
  differences. Only what `files.py` lets through is copied, so no keys, `.env` or hidden files.
- It is an ordinary coding agent: the same adapter, executor, ledger and pool, with a second `Settings` (`state/ask`, `state/ask-state`).
  The executor gets the agent from `Helper.load` instead of from an `agent.yaml`. Its runs are therefore not among the agent's own.
- In the copy it may edit without asking, where its program can tell that apart (OpenCode). Commands and other folders still need a yes. Programs that never
  ask, such as Pi, are not offered.
- `about.json` holds the version each file had when it was copied. Before each message, files nobody changed are brought up to date. A file
  that both sides changed is a clash: nothing is saved until the person starts over.
- `POST /agents/<id>/ask/save` takes the versions that were shown, before and after. Anything else answers 409.
- Loading the copy runs code the person may not have read. So it is a button, not something that happens by itself.

## Outside: MCP

- `connect.py` calls the service's own routes in the same process. It has no other way to an agent, so every rule of the page holds.
- Each request stands alone (`stateless`), so clients survive a restart of the service.
- Tools that write are only there with `DOCK_EDIT=1`.

## Knowledge

- `src/dock/skills/` is the one place that says how agents are made. Ask, the MCP server and `dock skills` all read it. A test checks that each
  framework has a skill that names its packages.
- `knowledge.py` reads the official lists of pages (`docs` in each entry of `kinds/`). Words are compared here; only addresses of pages go out.
  Context7 gets the question, so a person has to turn it on.

## A folder

`bring.py` copies a folder and guesses `framework` and `entry` from the code without running it. The guess may be wrong; loading shows it.
