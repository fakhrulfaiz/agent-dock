# Templates

For people who build agent-dock. What a person sees is in [the web page](../admin-page.md#plan-and-execute).

## What a template is

A folder in `src/dock/templates/`. It is an ordinary agent (`agent.yaml`, code, `pyproject.toml`, `tests.yaml`) that loads as it is, plus
`template.yaml`: `name`, `pattern`, `kind`, `about`, `tools` (those ticked at first; left out when it takes none) and `fields`.
The folder's name is its id, in the form, in `dock new` and in `create_agent`. Each becomes a starter, listed after the forms of its kind.

There is one folder for each pattern and framework. There is no common format that frameworks are made from: the code is the only truth.

## How the form fills it

`templates.make` writes over top-level statements of the code, found with `ast`, and nothing else:

- a field names a constant, such as `PROMPT`. What stands in the code is what the form begins with, and its type says whether it is text or a number;
- `MODEL` gets the chosen model, and `TOOLS` the ticked tools, which come with `tools.py`;
- a function `chat_model(name)` and the import of its class are replaced for the chosen provider. The package in `pyproject.toml` changes with it.

Text from the form only ever becomes a string (`starters.literal`).

## A second framework or pattern

- Another pattern: a new folder. No other change.
- Another framework: `templates=Code(...)` on its kind, which says how `chat_model` and the import of `tool` are written, and a folder.
  The rule that replaces imports of `langchain_*` in `templates.make` is for LangChain; a framework with other classes moves it into its `Code`.

## Plan-and-execute

`plan → execute ⇄ tools → replan → execute or answer`. The steps of one message are in `todo` and `done`; the model and its tools work in
`work`, which is emptied after each step, so the conversation holds only the messages and the answers.

- The plan is a numbered list in text, and the second look answers `DONE`, `KEEP` or a new list. No structured output is asked for: not every
  OpenAI-compatible model has it, or takes a forced tool choice.
- The limits are constants. Past `MOST_STEPS` the answer is told what was left. Past `MOST_REPLANS` the list stays and the model is not asked to change it.
- The old plan-and-execute notebooks of LangGraph are archived. The graph is written from the current `StateGraph` API, not copied from them.
