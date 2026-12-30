# Another model without a change of the code

Status: built on 2026-12-31. For people who build agent-dock. How to use it is in [keys.md](../keys.md#use-another-model).

**Goal:** a person chooses which model answers an agent: one for all, one for each model in the code, or one for a chat. The code stays as it is.

**Checked before:** 43 agents from GitHub got one message each against a stand-in. 18 asked a model at the address that agent-dock gave them, and all 18 were answered with every model
swapped to one of another provider. Two had an address in their code. The others stopped earlier, for other reasons. Of the forms, Gemini's and OpenAI's Responses API were the most.

## How it works

```
agent -- its form --> agent-dock -- chat request, real key --> the provider that answers
                        |      ^
                        v      |  chat request, a token for this one request
                        LiteLLM (only when the form differs)
```

- `swaps.py` has the setting, the providers, and what each does not take in a chat request. `connections.py` has the way of a request (`Swapped`, `_swap`). `translating.py` keeps the
  process of LiteLLM, `worker/_dock_translate.py` is what runs in it, with the packages of `_dock_translate.txt`, pinned with their hashes.
- Every key and address variable of the five providers that agents ask leads to agent-dock, each provider under a path of its own, so that a request tells whose form it has.
- All that answer are asked with plain chat requests, also Gemini and Anthropic, at their compatible addresses. So there is one place where keys are added and tokens counted, and
  LiteLLM only has to translate to one form. It asks agent-dock back, with a token for one request, and never has a key.
- In its own form and to its own provider, a request only gets another model name.
- A JSON Schema goes into the words for the system where a provider does not keep to one by itself (DeepSeek, Anthropic, Groq).
- A chat with a model of its own gets a process of its own (`Pool._living` compares `swap`), as a process has one token, and that has one swap.
- What agents asked is in `<id>.asked.json`, for the lines in Settings. The default model is in `.model.json`.

**Update the packages:** `uv pip compile --universal --python-version 3.12 --generate-hashes --no-header --no-annotate` with `litellm==…` and `aiohttp`, then `tests/test_swap.py`.
