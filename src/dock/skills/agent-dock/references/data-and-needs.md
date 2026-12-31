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
- LangGraph agents automatically receive a persistent SQLite `runtime.store` (`BaseStore`) when they do not compile their own store. Saved items appear under **Data → Memory**, where the person can inspect, remove one, or clear all.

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
