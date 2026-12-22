# Ways in for apps

How apps talk to agents without knowing what is behind them. For people who use it: [use-from-your-app.md](../use-from-your-app.md) and [web-page.md](../web-page.md).

## Rules

- What leaves is named one by one (`Talk.take` in `ways.py`): the reply, names of steps, questions, problems, tokens. A new field of our own events goes to no app until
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

Written from our own events for version 1.0, without the connectors of the frameworks. Those would send the state and the arguments of tools to the page, and there is none for
coding agents and programs. Checked with the official client (`@ag-ui/client`).
