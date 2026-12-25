# Google ADK agents

agent-dock runs agents made with Google's [Agent Development Kit](https://google.github.io/adk-docs/). Put `framework: adk` in `agent.yaml`:

```yaml
name: Language desk
framework: adk
entry: agent:build
models: [gemini-2.5-flash, gemini-2.5-pro]
env: [GOOGLE_API_KEY]
```

Copy `agents/language-desk` for a start. It hands your text to a translator or a proofreader:

```sh
export GOOGLE_API_KEY=your-key
uv run dock run language-desk "Good morning, in Malay please"
```

## The entry

`entry` names an agent, or a function that makes one. A function with an argument gets the model that was chosen for the
message, or `None`:

```python
from google.adk.agents import LlmAgent

def build(model: str | None):
    return LlmAgent(name="helper", model=model or "gemini-2.5-flash", instruction="Answer in a few clear sentences.")
```

`SequentialAgent`, `ParallelAgent`, `LoopAgent` and workflows can be the entry too. When several agents reply at the
end, their replies are put together.

The person's message is the input. Leave `input` and `output` out of `agent.yaml`. With [`takes` and `returns`](agent-yaml.md#json-in-and-out), the message arrives as JSON in a text, and the
instructions should say which JSON to write.

## Models that are not Gemini

ADK reaches other models with LiteLLM. Add `litellm[mcp]==1.106.2` to `pyproject.toml`:

```python
from google.adk.models.lite_llm import LiteLlm

LiteLlm(model="deepseek/deepseek-flash")  # reads DEEPSEEK_API_KEY
```

An agent made on the page has this already when you choose such a provider.

## Questions

A tool that needs a yes is asked about first:

```python
FunctionTool(pay, require_confirmation=True)
```

The person sees `Allow pay (amount: 5)?` with two buttons, **Allow** and **Do not allow**. Typing `yes` works too, and the work goes on from there after the answer. A question from a workflow
is shown the same way.

## Conversations

ADK keeps each conversation in a file of this agent, so it continues after a restart. A message that was stopped or failed halfway
is taken out before the next one.

## Run again from a step

When something failed late, or you repaired a tool, [begin with that step](run-again.md) instead of sending the message once more. A tool runs with the same input as
then, without asking the model for it.

## Files

Text files become part of the message. Pictures and PDF files go to the model when you turn them on. `give_file` from `dock_tools` gives a file to the person. See [Files and pictures](files.md).

LiteLLM takes pictures out for models that it does not know can see. Use the current name of a model: with `deepseek-flash` pictures arrive, with the old name `deepseek-chat` they do not.

## Privacy

ADK's telemetry is off, and `.env` files are not read. LiteLLM uses the price list it came with instead of loading a new one.
