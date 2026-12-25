# Ways in for apps

How apps talk to agents without knowing what is behind them. For people who use it: [use-from-your-app.md](../use-from-your-app.md) and [web-page.md](../web-page.md).

## Rules

- What leaves is named one by one (`Talk.take` in `ways.py`): the reply, names of steps, questions, problems, tokens, and what `shows` names. A new field of our own events goes to no app until
  somebody adds it there. A2A is different: it has carried `metadata` from the start, and the Agentry plugin reads it.
- Plain JSON and AG-UI send their message through the handler of A2A, inside the process. So waiting, stopping, limits and repeated messages have one implementation.
- A run belongs to the service, not to the connection. A `Talk` reads it to the end. Whoever sends the same message again joins it, or gets the saved result.
- An error of the person's (422, 409, 403) means that nothing ran. 502 means that the agent ran and failed.

## Tokens of apps (`apps.py`)

- `may` is a list of what is allowed, not of what is forbidden. A new route is closed to apps until it is added.
- Only the hash is kept. The token is long and random, so a plain SHA-256 is enough.
- A conversation belongs to the app that began it (`owners` in the ledger). One that began with `DOCK_TOKEN` belongs to nobody, and no app can use it. `DOCK_TOKEN` can use all.
- What an app asks over A2A is checked after it was read by the parser of the A2A library. That takes `contextId` and `context_id`, so a check of the JSON itself could be led astray.
- An app is not a person. Telling its people apart is the work of the app, and the documentation says so. Accounts for people would be another product.
- `studio.py` makes tokens only with editing on. `dock app` does it without, as whoever can run it can read the state folder anyway.

## JSON in and out (`forms.py`)

- `takes` and `returns` become a JSON Schema when `agent.yaml` is read. The service checks, so each kind behaves alike. The process only gets the names of the fields and, for each
  message, `data`.
- LangGraph and CrewAI put fields where they belong. A function and a program get `data`. Google ADK and Pydantic AI get the JSON as text, and what a model writes is checked.
- A model often puts its JSON between fences. These are taken off. Nothing else is repaired: a guess could change what the agent meant.
- `$ref` to another address is refused, as following it would be a request nobody asked for.

## Telling an app (`tell`)

agent-dock posts from inside a network to an address in a request, so only hosts named where it is started are called, and redirects are not followed. The note has no content and no
signature: the app fetches the result with its token.

## AG-UI

Written from our own events for version 1.0, without the connectors of the frameworks. Those would send the whole state and the arguments of all tools to the page, and there is none for
coding agents and programs. Checked with the official client (`@ag-ui/client`) and with CopilotKit.

- `shows` (`pages.py`) is a list of names, so a new field of the state stays inside until somebody names it. The adapter sends only these, and the service looks at the names again. They
  travel in the `metadata` of A2A (`state`, `tool`), so the order of all events stays right. Whoever may talk to the agent over A2A sees them too: they were named to be seen.
- A tool of the page stands on the path of MCP tools (`Work.asks`), as a question that no person answers. So it works for all kinds, holds only its run, and ends with the same time limit.
  Pages do several tools one after the other. AG-UI also lets a page do them at once, which would save a request and need a second state for half-answered runs.
- Tools have to be in `agent.yaml`, although AG-UI sends them with each message: a graph is built before the first page is there, and what a page may tell a model is for the owner of the
  agent to decide. A tool that the page has and `agent.yaml` has not is ignored.
- `page_state` is written as `takes`, so the service checks a value for all kinds in one place, before the agent runs. A page sends back all it was shown, so the adapter changes only what is
  different from what the page would see now, and a list with a reducer is replaced (`Overwrite`). A value of the agent that does not fit its own `page_state` is not shown: the page
  would send it back, and each message would fail.
- What a model thinks goes to our own page always and to others with `reasoning` under `shows`. It is not kept: it can repeat all that the agent was given.
- `context` is added to the message in words. It is what the person could have written, so it gives a page no power it did not have.
