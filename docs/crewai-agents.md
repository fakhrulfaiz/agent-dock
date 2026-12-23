# CrewAI agents

agent-dock runs a CrewAI `Crew`. Put `framework: crewai` in `agent.yaml`:

```yaml
name: Research crew
description: A researcher and a writer explain a topic
framework: crewai
entry: crew:build          # the function "build" in crew.py
model: deepseek-flash
models: [deepseek-flash, deepseek-v4-pro]
env: [DEEPSEEK_API_KEY]
```

The complete example is in [`agents/research-crew`](../agents/research-crew). Its `pyproject.toml`
is a good one to copy. The first install takes a while, because CrewAI is large.

## The entry

`entry` names a function that returns a new crew:

```python
def build(model: str | None) -> Crew:
    llm = LLM(model=f"deepseek/{model or 'deepseek-flash'}")
    ...
    return Crew(agents=[researcher, writer], tasks=[research, write])
```

`model` is the one the caller chose from `models`. Leave the parameter out if you have no choices.

`entry` can also be a ready-made `Crew`. That is shorter, but the crew then always uses the model
written in its code.

For a project made by `crewai create`, name the class: `entry: src.shop.crew:Shop`. agent-dock calls its `crew` method for each run.

For another model provider, change the `LLM` line as
[CrewAI describes](https://docs.crewai.com/concepts/llms) and put that provider's key in `env`.

## Input

The message fills the crew's `{placeholder}`. In this task it is `{topic}`:

```python
Task(description="List what a reader should know about this topic: {topic}", ...)
```

If the crew has several placeholders, say which one gets the message with `input: topic`. The
others must be filled by your own `before_kickoff` code.

Or let an app send an object that fills several: `takes: {topic: text, tone: text}` in [`agent.yaml`](agent-yaml.md#json-in-and-out).

## Output and steps

The reply is the output of the last task. It arrives in one piece when the crew is done. While it
works, you see a step for each task, with the role of the agent doing it. `output` in `agent.yaml`
has no effect.

## Run again from a task

When a later task failed, or you changed it, [begin with that task](run-again.md). It gets the results of the tasks before it from the earlier run. What fills the
placeholders is as it was, and functions under `before_kickoff` and `after_kickoff` run as always. It needs `crewai` 1.14 or newer.

## Several at once

Each running crew has a process of its own, so stopping one is immediate and leaves the others
alone. One agent runs up to 4 crews at a time; more messages wait for their turn. Change that
with [`DOCK_CREW_PROCESSES`](settings.md).

## Files

Text files become part of the message. Pictures and PDF files go to the model when you turn them on. `give_file_and_wait` from `dock_tools` gives a file to the person. See [Files and pictures](files.md).

## What is not supported

- **Conversations.** Every message is a new run. The crew does not see earlier messages.
- **Questions.** A task with `human_input=True` is refused, because it waits for a terminal.

## What is switched off

CrewAI normally sends usage data to its makers and looks for new versions. agent-dock switches off
its telemetry, tracing and version check, also when your code asks for `tracing=True`. It also
stops CrewAI from reading `.env` files. Tools you add can still use the network.

## A warning about memory

With `memory=True`, a crew remembers things between runs. Two things to know first:

- All conversations share that memory. What one person writes can turn up in another person's reply.
- CrewAI's standard setup sends the text to OpenAI to index it, and needs an OpenAI key.

`uv run dock check <id>` warns you when a crew has memory.
