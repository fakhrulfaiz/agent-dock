# Model connections

Status: draft of 2026-12-22, not approved, not built. For people who build agent-dock. Backlog: "Model connections".

**Goal:** an agent uses a model without having the real key, and agent-dock counts the tokens. This is the base for keys on the page,
budgets and run records, which each come later with a design of their own.

**Not goals of this step:** keys on the page, limits, prices, aliases, another model when one fails, trying again (the libraries do that),
translating between protocols, Anthropic-style providers, saving prompts, sign-ins with a subscription.

**It would be a failure if** the page claims that every token is counted, a key reaches an agent or a log, or an agent without a
connection behaves differently than today.

## What a person writes

```yaml
name: Chat
entry: graph:builder
connection: deepseek      # instead of env: [DEEPSEEK_API_KEY]
model: deepseek-chat
```

The key is set where the service starts, as today: `export DEEPSEEK_API_KEY=...`. The agent's code does not change.

| `connection` | Key | Default address | Change the address with |
|---|---|---|---|
| `deepseek` | `DEEPSEEK_API_KEY` | `https://api.deepseek.com/v1` | `DOCK_DEEPSEEK_URL` |
| `openai` | `OPENAI_API_KEY` | `https://api.openai.com/v1` | `DOCK_OPENAI_URL`, also for services that speak the same protocol |

- Without the key the agent shows "Needs a key", as today.
- The same key in `env` too is a mistake: "DEEPSEEK_API_KEY comes from the connection. Remove it from env".
- A coding agent cannot have a connection. It uses its own sign-in or a key in `env`.
- An agent has one connection. One that needs two providers uses `env` for the other.
- Settings on the page gets a choice, "Connection". The form for a new agent stays as it is.

## How it works

```
agent process -- its own token --> 127.0.0.1, a free port, in agent-dock -- the real key --> the provider
```

1. Whatever starts agents (`dock serve`, `dock run`, `dock check`) opens the pass-through on a free port of `127.0.0.1` when the first agent with a
   connection starts. It is never on `DOCK_HOST`, and has nothing to do with `DOCK_TOKEN`.
2. Each process gets a random token of its own. It is put in the key's variable, and our address in every variable the libraries
   read: `DEEPSEEK_API_BASE` (LangChain) and `DEEPSEEK_BASE_URL` (CrewAI); `OPENAI_BASE_URL` and `OPENAI_API_BASE`. `127.0.0.1` is added to `NO_PROXY`.
3. A request with a known token goes to the same path under the provider's address, with the real key. Only `GET` and `POST`, no redirects.
   An unknown token gets 401. The token stops working when the process ends.
4. The answer goes back piece by piece. Status and errors are passed on as they are, apart from the real key, which becomes `***`.
5. When the agent closes the connection, as Stop does by ending its process, the request to the provider is closed too.

**The one change to a request.** A streamed chat request that does not ask for token counts gets `stream_options.include_usage`. The extra last
piece is counted and not passed on, so the agent's code sees what it would have seen.

## Counting

- For a crew and a Python function, one process has one run at a time, so the token tells which run a request belongs to.
- A run shows what its kind reports. Only when that is nothing, it shows what the connection counted. The two are never added.
  So Python functions get tokens, and crews and LangGraph agents show the same numbers as today.
- A LangGraph process has several runs at once. Its requests are passed on, but not counted for a run.
- Runs that failed or were stopped also keep what was counted until then.
- When a request had no count, the run shows none, rather than a number that is too low.

## Honest limits, for the docs

- This is not a sandbox. It keeps a key out of the wrong place by mistake. Code that is out to do harm runs as you and can find it.
- Code that sets the provider's address itself goes past the connection. It then fails, as its key is only our token.
- Requests now pass through agent-dock, and only to the address of the connection. Nothing of them is saved or logged except the token counts.

## In the code

| Part | Change |
|---|---|
| `connections.py`, new | The table of providers, the listener, tokens, passing on, counting |
| `agents.py` | The field `connection`; `missing_variable` also looks at its key |
| `kinds/kind.py` | `connects: bool = True`, false for coding agents. No other code asks for the kind |
| `process.py` | `agent_env` adds the token and addresses; a worker says which run it has |
| `executor.py` | Fills in missing usage at the end of a run |
| `studio.py`, `web/` | The setting |
| `pyproject.toml` | `httpx==0.29.0` becomes a direct dependency. It is installed already through `a2a-sdk` |
| `agents/chat`, `agents/research-crew` | Use `connection: deepseek` |
| Docs | `agent-yaml.md`, `settings.md`, `security.md`, `architecture.md`, `python-agents.md`; the rule in `AGENTS.md` on where data goes |

The contract with the process stays at version 1: it only gets other values in its environment. `plugin/` is not touched.

## Approaches

| | For | Against |
|---|---|---|
| **Pass-through inside agent-dock** (chosen) | Nothing to install, knows the agent and the run | We keep it working |
| agent-dock starts CLIProxyAPI | Many providers at once | A second program to update, with subscription sign-ins and disguising that providers forbid |
| Only document a proxy beside it | Almost no work | No link to agents or runs, so no budgets later |

Its place was a second choice. A route in the service was dropped: `dock run` has no service, and the route would be on the network when `DOCK_HOST` is opened.

## Tests

With a fake provider on a free port that accepts only the real key. On Linux and Windows.

- A LangGraph agent, a crew and a function answer, and the real key is not in their environment.
- A function's run shows its tokens, also when it did not ask for them and reads `choices[0]` of every piece.
- Usage reported by a kind is not counted twice.
- Pieces arrive one by one. Stop closes the request to the provider.
- A wrong token, and one of a process that has ended, get 401.
- An error of the provider reaches the person without the key.
- `dock run` works without the service. An agent without `connection` starts no listener.

Tried before this design, with a throwaway version and a fake provider: the first two, apart from the check of the environment, and that the
libraries recover from two 429 answers by themselves.

## Left to the builder

Names inside the code, how the listener shares the event loop, and how a stream is cut into pieces.
