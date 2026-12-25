# OpenAI Agents SDK

agent-dock runs agents made with the [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/) for Python. Put `framework: openai-agents` in `agent.yaml`:

```yaml
name: Help desk
framework: openai-agents
entry: agent:build
models: [deepseek-flash]
env: [DEEPSEEK_API_KEY]
```

Copy `agents/help-desk` for a start. It hands your question to the right agent, and asks before it pays money back:

```sh
export DEEPSEEK_API_KEY=your-key
uv run dock run help-desk "Where is order 1001?"
```

## The entry

`entry` names an `Agent`, or a function that makes one. A function with an argument gets the model that was chosen for the
message, or `None`:

```python
import os
from agents import Agent, OpenAIChatCompletionsModel
from openai import AsyncOpenAI

def build(model: str | None):
    client = AsyncOpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    llm = OpenAIChatCompletionsModel(model or "deepseek-flash", client)
    return Agent(name="helper", model=llm, instructions="Answer in a few clear sentences.")
```

With a model of OpenAI itself, its name is enough: `Agent(name="helper", model=model or "gpt-4o-mini", ...)`. That reads `OPENAI_API_KEY`.

The person's message is the input. Leave `input` and `output` out of `agent.yaml`. With [`takes` and `returns`](agent-yaml.md#json-in-and-out), the message arrives as JSON in a text, and the
instructions should say which JSON to write.

Do not call `Runner` yourself. agent-dock runs the agent. For one message it may ask its models up to 50 times.

## Several agents

An agent hands over to those in its `handoffs`. Each one that works is a step, and the picture shows all of them:

```python
front_desk = Agent(name="front_desk", model=llm, instructions="...", handoffs=[orders, refunds])
```

The agent that spoke last also gets the next message of the conversation. Put `front_desk` in the `handoffs` of the others when they should be able to hand back.
An agent used as a tool (`as_tool`) shows as a tool.

## Questions

A tool that needs a yes is asked about first:

```python
@function_tool(needs_approval=True)
def pay_back(number: str, euros: float) -> str: ...
```

The person sees `Allow pay_back (number: 1001, euros: 40)?` with two buttons, **Allow** and **Do not allow**. Typing `yes` works too. After a yes the tool runs. After a no the model is told, and
answers without it. The question is still there after a restart.

## Conversations

Each conversation is kept in a file of this agent and continues after a restart. A message that was stopped or failed is left out.

## Run again from a step

When something failed late, or you repaired a tool, [begin with that step](run-again.md) instead of sending the message once more. A tool runs with the same input as
then, without asking the model for it.

## Files

Text files become part of the message. Pictures and PDF files go to the model when you turn them on. `give_file` from `dock_tools` gives a file to the person. See [Files and pictures](files.md).

## Privacy

By default this SDK sends a record of every run to OpenAI, also when the model is from somebody else. agent-dock turns that off. For a record of your own, see [Traces](traces.md).
