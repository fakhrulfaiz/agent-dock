# Ten agents from GitHub

What happens when agent-dock takes in an agent that somebody else wrote, for something else? On 28 and 29 December 2026 it was tried with ten public repositories. None was written for agent-dock. All ran [behind a fence](fence.md), as nobody here had read their code.

Each one was added by its address, set up, and repaired by OpenCode (most with DeepSeek V4.1 Flash, three with OpenCode's free model). A person saved the change, and then asked the agent something real.

| Agent | Framework | What was in the way | Asked | Result |
|---|---|---|---|---|
| [Deep Research](https://github.com/qx-labs/agents-deep-research) | Python | Its entry, another model | To read a web site and explain it | Answer with sources, 49 s |
| [Meu Emprego](https://github.com/R238Company/meu-emprego-novo) | CrewAI | An old CrewAI, another model | A résumé for a job | Five agents, 67 s |
| [Lutz Agents](https://github.com/lutzroeder/agents) | OpenAI Agents SDK | Its entry, another model | To write and run a program | Did it, 5 s |
| [Investment crew](https://github.com/liangdabiao/easy_investment_Agent_crewai) | CrewAI | An old CrewAI, sites it reads | A report on a company | Four analysts, 269 s. The figures were not checked |
| [Agentic Trading](https://github.com/kweinmeister/agentic-trading) | Python | Its entry | Prices that cross their average | The right decision to buy. Uses no model |
| [ADK Agents](https://github.com/AhsanAyaz/ai-agents-google-adk) | Google ADK | Packages that do not fit together | Posts about why cats sleep | Four agents, 24 s |
| [Pinescript Expert](https://github.com/FaustoS88/Pydantic-AI-Pinescript-Expert) | Pydantic AI | An OpenAI key while loading, a database | A Pine Script indicator | Code in 9 s. Without its database of documents, and it says so |
| [AI Doc Gen](https://github.com/divar-ir/ai-doc-gen) | Pydantic AI 1 | Packages that do not fit together | Notes on a folder of its own code | Read the files, 43 s |
| [FastAPI LangGraph](https://github.com/wassim249/fastapi-langgraph-agent-production-ready-template) | LangGraph | A package that had to be built, a database | A sum, with a greeting | Right, 31 s. The chat only, not its web app or its memory |
| [DATAGEN](https://github.com/zi-yue-1129/DATAGEN) | LangGraph | Its entry, questions in a terminal, a last step without its material | A report on six numbers | A team of nine, average and slope right, 292 s. Repaired three times |

## What it found in agent-dock

Most of the work was not in the ten agents. These were wrong in agent-dock, and are repaired:

- **A coding agent could take an agent out of its fence.** One removed `runs_in: fence` to add a database, and the code then loaded without a fence. Now only a person can do that, and a change that would not load is not saved either.
- Broken code was shown as "needs a key".
- Repairs of several agents at the same time shared one folder of packages.
- A repair was saved without the versions of the packages it was tried with.
- `aiohttp`, and `httpx` with a transport of its own, had no network behind a fence.
- An old CrewAI and Pydantic AI 1 did not fit the adapters.
- A `requirements.txt` beside a `pyproject.toml` with settings only was not read.
- A plain web address could not be in `values`.

## What it does not show

One question each is a sign of life and not a test of quality. The ten were picked because their framework is known here, so this is no share of all agents on GitHub.
