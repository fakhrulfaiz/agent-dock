# Model Swap, Embeddings, Connections & Keys

## Use another model without changing code (`swap:`)
Prefer `swap:` in `agent.yaml` over rewriting client code or `base_url`:
```yaml
swap: deepseek/deepseek-flash                    # answers for every chat model in the code
```
Or map specific models and embeddings:
```yaml
swap:
  embeddings: ollama/nomic-embed-text            # routes /embeddings (never routed via '*')
  gpt-4o: deepseek/deepseek-v4-pro
  "*": deepseek/deepseek-flash
```
- Hardcoded provider URLs (`api.openai.com`, `api.anthropic.com`, `generativelanguage.googleapis.com`, `api.deepseek.com`, `api.groq.com`) in `httpx`, `aiohttp`, and `urllib` are automatically intercepted when `swap:` is active.
- DeepSeek's `reasoning_content` is kept in memory across tool calls (never saved or logged) so thinking stays enabled.
- Custom OpenAI-compatible providers can be added under **Keys and accounts → Default model → Add OpenAI-compatible provider** and referenced as `<provider-id>/<model>`.

## Connections (`connection:`)
`connection: deepseek` (or `openai`, `gemini`, or `deepseek=OTHER_KEY`) keeps the real key in agent-dock and proxies requests while enforcing `limits: {minutes, tokens, money, at_once, waiting}`.

## Variables (`env`, `values`, `optional`)
- List every required secret/key in `env` (`NAME=OTHER` maps another saved key).
- Put plain non-secret defaults in `values: {LLM_PROVIDER: deepseek}`.
- Put keys the code can work without in `optional: [LANGSMITH_API_KEY]`.
- Never change an agent's provider or model on your own; if a key is missing, report which key is needed and which available keys could replace it.
