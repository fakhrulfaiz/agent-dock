# Data Stores, Memory & External Services

## Knowledge stores (`data:`)
An agent that searches its own texts (Milvus, Chroma, Qdrant, FAISS, Neo4j, pgvector) gets `data:` in `agent.yaml`, shown under **Data**:
```yaml
data:
  about: 20 papers about AI agents from arXiv, and the files you add
  load: python load.py       # runs in the agent's folder with its packages and env
  files: true                # person's added files are in folder DOCK_DATA
```
- Move ingestion into `load.py` so the agent only reads at chat time. When empty, answer `"There is no data yet. Press Load data."`
- Make `load.py` idempotent (never duplicate on re-run), print progress and a final summary line, and exit non-zero if nothing was loaded.
- Never run `load.py` yourself if it calls a paid model; the person presses **Load data**.

## Memory store (**Data → Memory**)
- **Data** separates **Knowledge base** (RAG/vector stores via `data:`) from **Memory** (per-agent isolated `<agent>.store.sqlite3`, CrewAI storage, and Deep Agents `memory/MEMORY.md`).
- Set `memory: true` in `agent.yaml` (or toggle **Memory** in **Settings**) for built-in persistent memory across frameworks:
  - **LangGraph:** automatic `AsyncSqliteStore` when `compiled.store is None`.
  - **Google ADK:** automatic SQLite `MemoryService` when code uses memory or `memory: true` (+ `remember`/`recall`/`forget` tools when `memory: true`).
  - **Pydantic AI & OpenAI Agents SDK:** built-in `remember`/`recall`/`forget` tools when `memory: true`.
  - **CrewAI:** enables `memory=True` and surfaces its SQLite storage in **Data → Memory**.
  - **Plain Python:** `context.memory` (`get`, `set`, `delete`, `list`, `search`) is always available.
  - **Deep Agents:** `memory/MEMORY.md` is synced in both **Harness** and **Data → Memory**.
- Users can search, add, edit, delete, and clear memories right from **Data → Memory**. Do not build a custom SQLite memory store when Agent dock's built-in memory fits.

## Databases & services (`needs:` and `setup:`)
```yaml
needs:
  db:
    image: pgvector/pgvector:pg17
    gives:
      POSTGRES_HOST: "{host}"
      POSTGRES_PORT: "{port}"
      POSTGRES_PASSWORD: "{secret}"
      POSTGRES_USER: app
      POSTGRES_DB: app
setup: python manage.py migrate --noinput
```
- Postgres, MySQL, Redis, MongoDB, Qdrant, and Neo4j need no extra `environment`. Never run Docker yourself or hardcode `localhost:5432` — read from env vars so the same code works locally and published.
- `needs:` cannot be combined with `runs_in:`; never remove `runs_in:` on your own.
