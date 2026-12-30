# Changing an agent on its picture

For people who build agent-dock. What a person can do is in [the web page](../admin-page.md#change-the-picture).

## Rules

- The agent's Python is the only truth. There is no second file that describes the graph.
- The code is read, never run, to work out a change.
- Only the places that change are written. Everything else, comments included, stays as it was, byte for byte.
- What an editor is not sure about, it refuses with one sentence. It never guesses.
- A person sees the change before it is saved.

## Parts

- `edit/source.py`, `Source`: one file. It finds places with `ast`, collects changes by position, and makes them together.
- `edit/__init__.py`, `Project`: the agent's files while a change is worked out. It also adds imports, packages, environment variables and
  the ready tools. Nothing is written to disk there.
- `edit/pieces.py`: a function from the code box or from a file of the agent. `edit/routers.py`: a router, which is one function that returns `Command`,
  a table of its ways and, for loops, a counter in the state.
- `edit/state.py`: the state of a LangGraph graph. It reads which fields a node's function uses. A function that does more with the state than can be
  read, such as passing it on, is named as unclear and never counted as "uses nothing".
- `edit/<kind>.py`, `Editor(agent, project)`: `offers()` says what can be done, `apply(action, at, values)` does it and returns a note.
  `edit/calls.py` is shared by the kinds where each thing is one call with named values.
- After a change to a graph the editor reads its own new text again. When the nodes and lines are not exactly what was asked for, it refuses.

## Between the page and the service

`GET /agents/<id>/edits` answers `board`, `nodes` (by node), `lines` (by `"from → to"`), each with a list of actions, and `joins`, the nodes
a new line can start from. `state` has the fields that nodes share, or nothing; their actions are in `nodes` under `state:<field>`, and `state:` adds one. An action has an `id`, a `label`, and `fields` with a `type` (`line`, `text`, `code`, `choice`, `tools` or `ways`), a value,
`words` when fields of the state can be put into it, and `when`: which other fields need which values for it to be shown. The page draws these and knows nothing about kinds. When only the code
can change the agent, the answer is 422 with the reason.

`POST /agents/<id>/edits` takes `action`, `at` and `values`. Without `versions` it answers with `changes`, each with `path`, `version`,
`before` and `after`, and saves nothing. With `versions`, the version of every file as it was shown, it saves. If a file is another one by then, it answers 409.
Undo writes `before` back through the usual routes for files.

## A new kind

Write `edit/<kind>.py`, set `editor` in its entry in `kinds/`, and add a test in `tests/test_edit.py` that changes a real agent, loads it, and looks
at its picture.
