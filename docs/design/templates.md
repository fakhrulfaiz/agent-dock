# Templates

For people who build agent-dock. What a person sees is in [the web page](../admin-page.md#architectures).

## What a template is

A folder in `src/dock/templates/`. It is an ordinary agent (`agent.yaml`, code, `pyproject.toml`, `tests.yaml`) that loads as it is, plus
`template.yaml`: `name`, `architecture`, `kind`, `about`, `tools` (those ticked at first; left out when it takes none), `fields` and
`order` (its place from simple to complex) and `picture`, the lines of its graph for the card on the page (a test compares it with the code;
Hand-off's leaves lines out, as all of them cannot be told apart on a card).
The folder's name is its id, in the form, in `dock new` and in `create_agent`. Each becomes a starter, listed by `order` after the forms of its kind.

A person chooses by architecture, not by job. The page lists the architectures of a framework together, also a form written in its
kind (ReAct, the chat agent).

There is one folder for each architecture and framework. There is no common format that frameworks are made from: the code is the only truth.

## The fields every template has

The request has `provider`, `model`, `key`, `address`, `prompt` and `tools`, under the same names as the chat agent's, so that one set of
tests can be run against every architecture. The code of each has `PROMPT`, `MODEL`, `TOOLS` and `chat_model`. An empty `prompt`
leaves the template's own.

## How the form fills it

`templates.make` writes over top-level statements of the code, found with `ast`, and nothing else:

- a field names a constant, such as `PROMPT`. What stands in the code is what the form begins with, and its type says whether it is text or a number;
- `MODEL` gets the chosen model, and `TOOLS` the ticked tools, which come with `tools.py`;
- a function `chat_model(name)` and the import of its class are replaced for the chosen provider. The package in `pyproject.toml` changes with it.

Text from the form only ever becomes a string (`starters.literal`).

## A second framework or architecture

- Another architecture: a new folder. No other change.
- Another framework: `templates=Code(...)` on its kind, which says how `chat_model` and the import of `tool` are written, and a folder.
  The rule that replaces imports of `langchain_*` in `templates.make` is for LangChain; a framework with other classes moves it into its `Code`.

## The architectures

Each folder stands alone: the few helpers that several need (`chat_model`, `model_of`, the tool loop) are the same text in each, on purpose.
No structured output or forced tool choice is asked for, as not every OpenAI-compatible model has it: lists, `PASS`, one word and `name: task`
are read from text, and what cannot be read has a harmless meaning. Where a model uses tools, it works in `work`, a list beside `messages` that
is emptied afterwards, so the conversation holds only the messages and the answers. Past a tool limit the model is called without tools.

| | Graph | What to know |
| --- | --- | --- |
| Reflection | `write ⇄ tools`, `write → review → write` or end | A new draft gets the draft before and its faults. The draft that reaches `MOST_DRAFTS` is not reviewed, as nothing would follow |
| Router | `route → facts ⇄ tools`, `writing` or `talk` | An unknown word goes to talk |
| Plan-and-execute | `plan → execute ⇄ tools → replan → execute` or `answer` | The plan is a numbered list; the second look answers `DONE`, `KEEP` or a new list. Past `MOST_STEPS` the answer is told what was left |
| Parallel workers | `split → Send(worker) → join` | A worker calls its tools itself, so that all can run at once without a shared list; an error in one is its result. An `interrupt` still stops the run |
| Supervisor | `supervisor ⇄ research ⇄ tools`, `write`, `check` | Written without `langgraph-supervisor`, which is archived. A reply that is not `name: task` is the answer |
| Hand-off | `front`, `facts ⇄ tools`, `writer`; the start goes to `holder` | A hand-over is a call of `hand_to_<name>`, and every call gets a result, or a provider refuses the history. The calls stay in the conversation |

The old notebooks of LangGraph are archived, so each graph is written from the current `StateGraph` API.
