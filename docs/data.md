# What an agent answers from

An agent that searches its own texts keeps them in a store, such as Milvus, Chroma, Qdrant, FAISS or Neo4j. **Data** shows what its code uses for that: where the texts come from, where they are kept,
how large the files are, and how much is in a Neo4j or Postgres that agent-dock started. The tab is there only for an agent that has a store or saved memories.

The **Data** tab separates **Knowledge base** (documents, vector stores, external databases, and the **Load data** command) from **Memory** (what the agent remembers across conversations).

- Every agent keeps its own isolated memory store (`<agent>.store.sqlite3` in state, plus CrewAI's storage folder and a Deep Agents harness's `memory/MEMORY.md`), so it stays portable for backup and export.
- Turn on **Memory** in **Settings** (`memory: true` in `agent.yaml`) to enable persistent memory across frameworks:
  - **LangGraph:** automatically attaches `AsyncSqliteStore` when `compiled.store` is not set.
  - **Google ADK:** attaches a persistent SQLite `MemoryService` whenever code references memory or `memory: true` (plus `remember`/`recall`/`forget` tools when `memory: true` and no memory tools exist).
  - **Pydantic AI & OpenAI Agents SDK:** attaches `remember`, `recall`, and `forget` tools when `memory: true`.
  - **CrewAI:** enables `memory=True` when `memory: true`, and surfaces its SQLite memory in **Data → Memory**.
  - **Plain Python:** `context.memory` (`get`, `set`, `delete`, `list`, `search`) is always available.
  - **Deep Agents:** `memory/MEMORY.md` is also shown and editable in **Data → Memory**.
- In **Data → Memory**, you can filter memories, add or edit entries (plain text or JSON), remove one item, or clear all.

**Load data** fills the store. **Add files** adds your own first, when the agent can read them. A file can have 20 MB. The agent has to be idle, as some stores can be open only once.

Most projects have no command for this. **Let a coding agent add it** writes the request for one. You see the changes before they are saved.

## In agent.yaml

```yaml
data:
  about: 20 papers from arXiv about AI agents, and the files you add
  load: python load.py
  files: true
```

| Name | What it is |
|---|---|
| `about` | What is in it and where it comes from |
| `load` | The command. It runs in the folder of the agent, with its packages and variables, for at most an hour. Its last line is shown as what was loaded |
| `files` | `true` when it reads the files that a person adds. They are in the folder of the variable `DOCK_DATA` |

`load` works for an agent with code that runs on this computer, without a fence. When something it needs is not running, agent-dock starts that first.

The files are kept beside the conversations, not in the folder of the agent. They do not go along when you publish.
