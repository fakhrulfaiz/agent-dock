# Model connections

Status: built on 2026-12-23. For people who build agent-dock. How to use it is in `docs/keys.md`; what is left is in the backlog.

**Goal:** an agent uses a model without having the real key, and agent-dock counts the tokens. This is the base for
budgets and run records, which each come later with a design of their own.

**Not goals of this step:** limits, prices, aliases, another model when one fails, trying again (the libraries do that),
translating between protocols, Anthropic-style providers, saving prompts, sign-ins with a subscription.

**It would be a failure if** the page claims that every token is counted, a key reaches an agent or a log, or an agent without a
connection behaves differently than today.

## What a person writes

```yaml
name: Chat
entry: graph:builder
connection: deepseek      # instead of env: [DEEPSEEK_API_KEY]
model: deepseek-flash
```

The key comes from the page or from where the service starts (`keys.py`). `deepseek=OTHER_KEY` takes one with another name. The agent's code does not change.

| `connection` | Key | Default address | Change the address with |
|---|---|---|---|
| `deepseek` | `DEEPSEEK_API_KEY` | `https://api.deepseek.com/v1` | `DOCK_DEEPSEEK_URL` |
| `openai` | `OPENAI_API_KEY` | `https://api.openai.com/v1` | `DOCK_OPENAI_URL`, also for services that speak the same protocol |
| `gemini` | `GOOGLE_API_KEY` | `https://generativelanguage.googleapis.com` | `DOCK_GEMINI_URL` |

- Without the key the agent shows "Needs a key", as today.
- The same key in `env` too is a mistake: "DEEPSEEK_API_KEY comes from the connection. Remove it from env".
- A coding agent cannot have a connection. It uses its own sign-in or a key in `env`.
- An agent has one connection. One that needs two providers uses `env` for the other.
- Settings on the page has a choice, "Connection". It moves the key out of `env`, or back. The form for a new agent stays as it is.

## How it works

```
agent process -- its own token --> 127.0.0.1, a free port, in agent-dock -- the real key --> the provider
```

1. Whatever starts agents (`dock serve`, `dock run`, `dock check`) opens the pass-through on a free port of `127.0.0.1` when the first agent with a
   connection starts. It is never on `DOCK_HOST`, and has nothing to do with `DOCK_TOKEN`.
2. Each process gets a random token of its own. It is put in the key's variable, and our address in every variable the libraries
   read: `DEEPSEEK_API_BASE` (LangChain) and `DEEPSEEK_BASE_URL` (CrewAI); `OPENAI_BASE_URL` and `OPENAI_API_BASE`; `GOOGLE_GEMINI_BASE_URL`.
   Pydantic AI has the address of DeepSeek in its code, so our adapter gives it to `DeepSeekProvider`. `127.0.0.1` is added to `NO_PROXY`.
3. A request with a known token goes to the same path under the provider's address, with the real key. Only `GET` and `POST`, no redirects.
   An unknown token gets 401. The token stops working when the process ends.
4. The answer goes back piece by piece. Status and errors are passed on as they are, apart from the real key, which becomes `***`.
5. When the agent closes the connection, as Stop does by ending its process, the request to the provider is closed too.

**The one change to a request.** A streamed chat request that does not ask for token counts gets `stream_options.include_usage`. The extra last
piece is counted and not passed on, so the agent's code sees what it would have seen.

## Counting

- For a crew and a Python function, one process has one run at a time, so the token tells which run a request belongs to.
- A run shows what its kind reports. Only when that is nothing, it shows what the connection counted. The two are never added.
  So Python functions and programs get tokens, and the others show the same numbers as before.
- A process of a `shared` kind has several runs at once. Its requests are passed on, but not counted for a run.
- Runs that failed or were stopped also keep what was counted until then.
- When a request had no count, or was cut off, the run shows none, rather than a number that is too low.

## A limit of tokens

`limits.py` has the tokens of each agent and day in `tokens.sqlite3`. A request is let through while what was used, and what is reserved for requests under way,
is below the limit. The reservation is a guess: the length of the request, and the longest answer it allows. So two requests at once cannot both take
the last part. After the answer the real count takes its place. When there is none, the guess for the request and the length of what arrived count.
A refused request gets 403, as libraries try again after 429.

## A limit in money

`prices.py` has what a person typed for each model, in `.prices.json`. We ship no list: it would be wrong after some weeks, and a budget that is wrong
in silence is worse than one that asks. The same reservation holds for money, with the price of the model named in the request. Without a price a
request of an agent with such a limit is refused, as nobody could say when the limit is reached.

An agent without a connection is counted after each message: with what its program says in US dollars, else its tokens times the price of its model.
What it says also counts when the message failed or was stopped. The two are never added for one message.

## Honest limits, for the docs

- This is not a sandbox. It keeps a key out of the wrong place by mistake. Code that is out to do harm runs as you and can find it.
- Code that sets the provider's address itself goes past the connection. It then fails, as its key is only our token.
- Requests now pass through agent-dock, and only to the address of the connection. Nothing of them is saved or logged except the token counts.

## In the code

`connections.py` has all of it: the table of providers, `read` for `agent.yaml`, `PassThrough` (the listener) and `Access` (what one process has). `Worker` in
`process.py` opens an access before its process starts and shuts it when the process has ended. `Worker.counted()` fills in what a kind did not tell.
`Kind.connects` is false for coding agents. The contract with the process stays at version 1, and `plugin/` is not touched.

## Approaches

| | For | Against |
|---|---|---|
| **Pass-through inside agent-dock** (chosen) | Nothing to install, knows the agent and the run | We keep it working |
| agent-dock starts CLIProxyAPI | Many providers at once | A second program to update, with subscription sign-ins and disguising that providers forbid |
| Only document a proxy beside it | Almost no work | No link to agents or runs, so no budgets later |

Its place was a second choice. A route in the service was dropped: `dock run` has no service, and the route would be on the network when `DOCK_HOST` is opened.

## Tests

`tests/test_connections.py`, with a stand-in for the provider that accepts only the real key. It runs the examples with only `agent.yaml` changed.
