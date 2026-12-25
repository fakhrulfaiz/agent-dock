# Pydantic AI agents

agent-dock runs agents made with [Pydantic AI](https://ai.pydantic.dev). Put `framework: pydantic-ai` in `agent.yaml`:

```yaml
name: Reminders
framework: pydantic-ai
entry: agent:build
models: [deepseek-flash]
env: [DEEPSEEK_API_KEY]
```

Copy `agents/reminders` for a start. It keeps a list, and asks before it deletes something:

```sh
export DEEPSEEK_API_KEY=your-key
uv run dock run reminders "Remind me to call Ada"
```

## The entry

`entry` names an `Agent`, or a function that makes one. A function with an argument gets the model that was chosen for the
message, or `None`:

```python
import os
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.deepseek import DeepSeekProvider

def build(model: str | None):
    llm = OpenAIChatModel(model or "deepseek-flash", provider=DeepSeekProvider(api_key=os.environ["DEEPSEEK_API_KEY"]))
    return Agent(model=llm, name="helper", instructions="Answer in a few clear sentences.")
```

The person's message is the input. Leave `input` and `output` out of `agent.yaml`. With [`takes` and `returns`](agent-yaml.md#json-in-and-out), the message arrives as JSON in a text, and the
instructions should say which JSON to write.

`pydantic-ai-slim[openai]` is enough for OpenAI, DeepSeek and every service with the same API. For another provider add its extra, such as
`pydantic-ai-slim[anthropic]`.

## Questions

```python
Agent(..., tools=[Tool(delete_reminder, requires_approval=True)])
```

The person sees `Allow delete_reminder (text: Call Ada)?` with two buttons, **Allow** and **Do not allow**. Typing `yes` works too. After a yes the tool runs. After a no the model is told, and
answers without it. The question is still there after a restart.

## Conversations

Each conversation is kept in a file of this agent and continues after a restart. A message that was stopped or failed is left out.

## Run again from a step

When something failed late, or you repaired a tool, [begin with that step](run-again.md) instead of sending the message once more. A tool runs with the same input as
then, without asking the model for it.

## Files

Text files become part of the message. Pictures and PDF files go to the model when you turn them on. `give_file` from `dock_tools` gives a file to the person. See [Files and pictures](files.md).

## Privacy

Pydantic AI sends nothing to its makers unless your code sets up Logfire. Its daily look for a new version is off.
