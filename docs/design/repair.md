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
- A `Job` has one `Side`, or two when it compares. A side is only what to put in the copy (the changes of a version, or those not saved) and which model to ask for. Everything that
  limits it still comes from the saved agent. The sides take turns, try by try.
- An earlier version whose `pyproject.toml` differs gets packages of its own in the folder of the try, which go with it.

## Again from a step

`metadata.again` names a run and one of its steps. The executor finds both in the ledger, keeps them as `origin` of the new run, and sends the conversation and the id of the step to the
process. The id of a step is the id of LangGraph's task, which it derives from the saved state before it, so the adapter finds that state by it. It copies only that state into the
new conversation, without what steps beside it had already given, so all of them run again. It is always a new conversation: the earlier one keeps its state, and what the person
read there stays true. Memory that a graph inside the graph keeps for itself (`checkpointer=True`) is not copied. Apps cannot do it, as their tokens see no runs.

## Tests (`cases.py`)

`tests.yaml` and the folder `test-files` belong to the agent's folder but are no code: changing them makes no new version and restarts nothing. Adding one appends to the file, so comments stay.

`Case.wrong` compares what a try did (`Seen`) with the test and gives every reason, the first one first. What nobody can know is a reason too, never a silent pass.

- The adapters tell which tools of its own an agent used only for names in `shows.tools`. So a try adds the names in `uses` and `avoids` there. That is only in the copy, and no page sees it.
- A tool that was held back is in `Seen.held`, not in `Seen.ran`: the agent chose it, but nothing happened. `uses` is content with that, as otherwise no test could have such a tool.
- The judge is asked last, for every reply, also when another check failed: the person paid for the reply and wants to know both.

## The judge (`judge.py`)

A model decides about a reply only when a person wrote `judge` into a test. It costs money and can be wrong in its own way, so nothing else in agent-dock lets a model decide.

- It asks through the address and the key of a connection (`connections.address_of`, `keys.value`), and reserves tokens and money in the budget of the agent as a connection does.
- Message and reply stand between marks made anew each time, and the request says that they are data. That makes it harder to talk it into a yes, not impossible.
- It answers with JSON, `yes` or `no` and a reason. Anything else is no answer, and the test does not pass.
- When it fails, the log has the provider and the kind of error, never the words.
- With two sides, both have the judge of the saved agent. Otherwise a version could be better only because it is judged by another model.

## Versions (`versions.py`)

One SQLite file for each agent. A version is written when a message or a change meets files that differ from the latest one, so changes from an editor are found too.
Going back goes through the same check as saving a change of a coding agent: the page sends the version it saw.
