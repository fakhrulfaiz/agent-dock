# The contract, version 1

How the service and the process of an agent talk. For people who build agent-dock. Why it is like this is in [core.md](core.md).
Programs in any language speak it too: [any-language.md](../any-language.md) is their guide. So fields may be added, but a change that breaks them needs a new version.

The service starts a process in the agent's folder. Both sides write one JSON object per line, in UTF-8: the service to the
process's standard input, the process to its standard output. What the process writes to standard error goes to the service log.
Unknown fields are ignored. When its input closes, the process ends itself and everything it started.

## Commands

| `op` | Fields | Answer |
|---|---|---|
| `load` | `protocol`, `framework`, `name`, `agent_dir`, `entry`, `input`, `output`, `model`, `env` (names only), `checkpoint` (a file for its saved state), `options` (what only this kind needs), `takes` and `returns` (the names of the fields, for an agent that has them), `tools` (of MCP servers: a list of `name`, `server`, `tool` (its name there), `description` and `schema`. With `server: agents` it asks another agent, and `tool` is the id of that agent. With `server: page` a web page carries it out), `shows` (`state` and `tools`: names a page may see, when there are some), `accepts` (the types of files its model gets), `adapter` and `files` (the folder with the files of all runs; both for the Python worker only) | `loaded` |
| `describe` | none. Only sent to a kind with `picture` or `offers` | `described` |
| `run` | `run`, `context` (the conversation), `messages` (a list of `id` and `text`, and `files` when some came with it), `model`, `resume`, `history`, `earlier`, `data`, `record`, `again`, `pause`, `more` | the events of the run |
| `result` | `run`, `id` (of a `call`), `ok`, `text`: what the tool answered, or why it was not used. `pictures`, only when there are some: a list of `id`, `type` (`image/png`, `image/jpeg`, `image/gif` or `image/webp`) and `data` in base64. The text has `[picture <id>]` in the place of each | none |
| `cancel` | `run`. Only sent to a kind that can stop a run itself; the process of any other kind is ended instead | `cancelled` |

- `resume` is true when the conversation waits for an answer.
- `history` is what a client says about the conversation before its first message here, as text, or null.
- `data` is only sent when the agent `takes` an object: the message as one, already checked. `messages` has it as text. Not sent with an answer. For `returns`, the `reply` is JSON as
  text, which the service checks.
- `record` is true when `agent.yaml` says so. Then a `step` or `node` may have `got` and `gave`, as text. The service ignores them otherwise, and never sends them to a client.
- Each of `files` has `id`, `name`, `type`, `size`, `path` (where the process can read it) and `text`: whether it is short enough and text, so that it can be put into a message.
- `again` is only sent to a kind with that ability, for a new conversation: `context` and `step`, the conversation and the id of a step in it. The run begins with the state from before
  that step. `messages` then has the message of the earlier run, only for reading. When what came before the step is gone, or the agent no longer has it, the run ends in an `error` with
  one sentence that says so.
- `again` may have `state`, for a kind with the ability `fork`: fields with their new values. The run then begins with the state from after the step, with these fields replaced, and that step does not run again.
- `pause`, for the ability `pause`: `before` and `after`, lists of the names of nodes. The run ends there with an `interrupt` whose `ask` has `paused`; `resume` with the text `Continue` goes on.
- `more`, for the ability `more`: other fields that the run begins with. `described` lists them as `more`, each with `name` and `type`.
- `settings`, for the ability `settings`: `effort` (one of `efforts`; another one is ignored, as they depend on the model), `plan` (it changes nothing before a person accepted its plan) and `alone` (nobody is there to answer, so it gets no questions).
- `earlier` is only sent to a kind with `history`: a list of `role` (`user` or `assistant`) and `content`, oldest first.

## Answers

| `type` | Fields |
|---|---|
| `loaded` | `ok`, `protocol`. When it loaded: `abilities`, `input`, `output`, `inputs`, `outputs`, `warnings`. When not: `problem`, one sentence, and `where`, a `file` and `line` or null |
| `described` | `view` with `graph` or `crew`, or with `models` (a list of `id` and `name`) and `model` (the one in use), or `problem`. With `settings` also `commands` (`name`, `about`, `hint`), `efforts` (`id`, `name`), `effort` and `plans` |
| `cancelled` | `run`, `clean`: whether everything the run started has ended |

A `graph` has `nodes` and `edges`. A node has an `id` and a `kind`: `start`, `end`, `function`, `tools`, `graph` (with its own `graph` inside), `chain`
or `agent`. It may have `title`, `sub` (a few words under the name, such as a model), `about`, `file`, `line`, `source`, `prompts`, `tools` and `asks`.
An edge has `from`, `to`, and when it is taken only sometimes `conditional` and `label`. The `path` of a step is the `id` of its node.

A process that speaks another version says so in `problem`. The service refuses a `loaded` with another version.

## Events of a run

Each has `run` and `type`. A run ends in exactly one of `done`, `interrupt` or `error`.

| `type` | Fields |
|---|---|
| `step` | `node` (its name), `id`, `path`, `state: running`. A step a person sees |
| `node` | `id`, `state`: `running`, `done`, `failed`, `waiting` or `refused` (the person said no). When an inner step starts, also `node` and `path` |
| `token` | `text`, the next piece of the reply |
| `plan` | `entries`, a list of `text` and `state` (`pending`, `running` or `done`). Replaces the plan before it |
| `spent` | `cost`: `amount` and `currency` of this run so far, or null, and `context`: `used` and `size` in tokens, or null. Replaces the one before it |
| `call` | `id`, `name`, `arguments`. Asks the service to use one of `tools`. The `result` may take long, as a person may be asked. Not an end of the run. For another agent it may have `files`, a list of names |
| `file` | `path`, and `name` when people should see another. Gives the person a file, which the service copies at once. With an `id` the service answers with a `result`; without one, a file that is refused fails the run |
| `state` | `values`, an object: all fields under `shows` as they are now. Replaces the one before it |
| `used` | `id`, and `name` with `arguments` when a tool of the agent itself starts, `result` when it ends, or all at once. Only for names under `shows`. Tools that go through `call` are not told again |
| `uncall` | `id`. Nobody waits for that `result` any more |
| `interrupt` | `question`, `usage`, and `ask` when there are choices: `text` (the question without them), `choices` (a list of `name` and `kind`), `step` (the id of the step it is about). A coding agent adds what it wants to do: `title` (empty when it only repeats the command), `command` and `paths`; and `plan`, Markdown, when it asks to go on with a plan. A question with a form has `many` (several can be chosen, answered as `1, 3`) and `own` (any other text is an answer too), and each of its choices `about` |
| `done` | `reply`, `streamed` (all pieces together), `usage` |
| `error` | `message`, one sentence without the values of keys, and `where` |

`step` and `node` may have `work`, for people who want to look: `kind`, `command`, `output`, `output_cut`, `changes` and `more` (files left
out). `said` is what a subagent said, whose step this is. A change has `path`, `new`, `text` (lines of a diff, or null when the file is too large), `added`, `removed` and `cut` (lines left out).

`step` and `node` may also have `about`, a few words that tell steps side by side from each other, an inner step `parent`, the
`id` of the step it belongs to, `at`, how many characters of the reply were there when it started, and at the end `tries`, one sentence for each earlier try that failed.

When a step starts it may have `again`, true or false: whether a run can begin with it. Without it, a run can begin with every step that has no `parent`. A step that says true has
an `id` that finds what was there before it, also after a restart.

`usage` is null, or `input_tokens`, `output_tokens` and `cached_tokens`.

## Abilities

| Ability | Meaning |
|---|---|
| `stream` | The reply comes in pieces |
| `steps` | It reports steps |
| `ask` | It can stop with a question and continue from that very point |
| `waits` | A question holds its process. The service keeps the process and sends the answer to it as the next `run`. Without an answer in time, or on Stop, the process is ended. With `ask` only |
| `models` | The caller's model has an effect |
| `offers` | It answers `describe` with the models it knows. Without `models` in `agent.yaml`, a caller may name any of them |
| `settings` | It takes `settings` with a message |
| `keeps` | It saves its conversations itself, and they continue after its process has ended |
| `history` | It saves nothing, so the service keeps the conversation and passes it on in `earlier` |
| `shared` | One process serves several runs at once. Without it, each running message has its own process |
| `picture` | It answers `describe` with a graph or a crew |
| `usage` | It reports tokens |
| `again` | A run can begin with the state from before a step of an earlier one. The id of a step finds that state again. LangGraph and Google ADK save each step themselves. For the others `worker/_dock_points.py` keeps what a step began with |
| `fork`, `pause`, `more` | It goes on after a step with a changed state, waits at nodes, and takes other fields beside the message. LangGraph |

## Programs that are not ours

A kind with a `command` starts that instead of the worker, after its `build` when files changed. `src/dock/messages.py` checks each of its messages, fills in what may be
left out, and turns a mistake into one sentence. Lines that are not messages go to the log. A program always has `waits`, never `shared` or `offers`, and `history` unless it has `keeps`.
It has a minute to answer `load`. The helper files are in `src/dock/starters/`: `dock.mjs` and `dock.go`. Change them together with this page.

A kind with neither `keeps` nor `history` starts afresh with every message, as crews do.

## Agents that run somewhere else

The kind `a2a` has an adapter that is a client of A2A, with the library the service has anyway. So everything the service does with an agent works for it too: runs, limits,
Stop, files, and other agents that ask it. It is `shared`, as it only waits. It keeps which conversation it is there, and which task waits for an answer. The library
speaks 1.0 and 0.3. When a server ends its stream early, or never had one, the adapter asks for the task until it is over.
The token is sent only when all addresses in the card have the origin of the address a person wrote. Otherwise a card could send it anywhere.

## In the service

`src/dock/kinds/` has one entry per kind, which is all the service knows about it before a process runs: its name, its adapter,
whether it is `shared`, `waits` or `stops` a run itself, how many processes it may have, its part of `agent.yaml`, extra environment variables, and the agents it can start with. `check` raises one
sentence when a setting is wrong or something the kind needs is missing on this computer.

A kind may have an `editor`, which changes its agents on the picture. See [editing.md](editing.md).

A new kind is an entry there, an adapter in `src/dock/worker/`, and a sample in `tests/samples.py`, which `tests/test_contract.py`
then puts through the same tests as the others.
