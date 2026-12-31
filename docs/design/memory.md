# Data: Knowledge base vs. Memory

The **Data** tab separates two distinct things an agent uses:

1. **Knowledge base** — read-only or periodically loaded domain data (vector stores like Chroma, Qdrant, Milvus, FAISS, pgvector, uploaded documents, external databases, and the **Load** command).
2. **Memory** — what the agent remembers across conversations (user preferences, facts, notes), editable and clearable by the person at any time.

## Storage: isolated per agent

Agent dock is an agent builder, so every agent keeps its own isolated storage (never shared across agents) so it stays portable for backup and export:

- **Structured key-value memory:** `<state_dir>/<agent_id>.store.sqlite3` (or `<fence_data>/<agent_id>.store.sqlite3` when fenced), using LangGraph's `store(prefix, key, value, created_at, updated_at)` table schema so LangGraph's `AsyncSqliteStore` and Agent dock's lightweight `_dock_memory.Store` read and write the exact same file.
- **CrewAI native memory:** CrewAI's own `CREWAI_STORAGE_DIR` (SQLite `long_term_memory_storage.db` and sibling storage files), read alongside the store in **Data → Memory** with per-item delete for SQLite rows and **Clear all**.
- **Deep Agents harness memory:** `memory/MEMORY.md` inside the harness folder, shown and editable in **Data → Memory** in sync with the **Harness** tab.

## Opt-in `memory: true` in `agent.yaml` (and Settings)

Every agent has an optional `memory: true | false` setting in `agent.yaml` (toggled in **Settings**):

| Framework | Behavior when `memory: true` (or referenced in code) |
|---|---|
| **LangGraph** | Automatically attaches `AsyncSqliteStore` when `compiled.store is None`. `memory: true` also shows the **Data** tab immediately. |
| **Google ADK** | Attaches `SqliteMemoryService` backed by `{agent_id}.store.sqlite3` whenever code references memory (`load_memory`/`preload_memory`/`memory_service`) or `memory: true`. When `memory: true` and no memory tools exist yet, also provides `remember`, `recall`, and `forget` tools. |
| **Pydantic AI** | When `memory: true`, attaches `remember`, `recall`, and `forget` tools backed by `{agent_id}.store.sqlite3`. |
| **OpenAI Agents SDK** | When `memory: true`, attaches `remember`, `recall`, and `forget` tools backed by `{agent_id}.store.sqlite3`. |
| **CrewAI** | When `memory: true`, enables `memory=True` on the crew if not set, and surfaces `CREWAI_STORAGE_DIR` memories in **Data → Memory**. |
| **Plain Python** | `context.memory` (`get`, `set`, `delete`, `list`, `search`) is always available, backed by `{agent_id}.store.sqlite3`. |
| **Deep Agents** | `memory/MEMORY.md` is built in and also surfaced in **Data → Memory**. |

## API and UI

- `GET /agents/{id}/data` returns both Knowledge base info and `memory` entries (`source`: `"store" | "crewai" | "harness"`, `namespace`, `key`, `value`, `updated`, `editable`, `deletable`).
- `PUT /agents/{id}/data/memory` adds or updates an entry (accepts plain text or JSON automatically; namespace defaults to `"default"`).
- `DELETE /agents/{id}/data/memory` deletes one entry (`source`, `namespace`, `key`) or clears all memory for the agent.
- The **Data** tab renders **Knowledge base** and **Memory** as clearly separated cards, with search/filter, Add/Edit, per-item Delete, and Clear all on **Memory**.
