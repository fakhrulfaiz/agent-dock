# Agents that call each other, more over AG-UI, forms, packing, files

For agentic workers: work through the boxes in order, in this worktree, with a failing test before each piece of code (superpowers:test-driven-development).
Commit after each numbered part, when its tests pass. Do not push. AGENTS.md holds. Merge `develop` in before each commit to it: another session works there too.

**Goal:** agents of different frameworks work together, web pages and people can give and get more than text, and chosen agents become one image.

**Decisions**
- `agents` in `agent.yaml` names the agents an agent may use. Each becomes a tool, `ask_<id>`, on the path that tools of MCP servers take already. So every kind and
  language has it at once. In code: `ask_agent("writer", text)`; on the picture: a node **Another agent**.
- Each call is a conversation of its own, so calls side by side work. The asking agent has to say all that is needed.
- A question of the agent that was asked goes to the person, and the answer goes back to it. `ask: true` asks the person before each call.
- Circles are refused when the agent starts, and again at the call. At most 5 deep. Stop, and the end of the time, stop everything below too.
- Tokens count for the agent that uses them. The run says who asked for it.
- AG-UI: `shows` in `agent.yaml` names fields of the state and tools whose details a page may see. Nothing else leaves. `page_tools` are tools that the page carries out: declared in
  `agent.yaml`, since a graph is built before a page is there. The run is held, as for a question about a tool.
- What a page says about itself (`context`) is added to the message, in words the person could have written.
- `takes` and `returns`: a table of fields in Settings, and fields in the chat instead of JSON.
- `dock build` makes an image from chosen agents, with their packages installed and nothing secret in it.
- Files as in `docs/design/files.md`.

## 1. Agents that call each other
- [x] `src/dock/team.py`: read `agents`, tools from them, circles, depth, the call; `executor.py`: use, relay a question, stop below, `runs.caller`
- [x] `dock_tools.ask_agent`, functions, JavaScript and Go, all kinds in `test_contract.py`
- [x] The picture: a node that asks another agent (LangGraph). Settings: **Other agents**. Runs: who asked
- [x] Docs, skills. The guide has the examples; an agent of its own would only repeat them
- [x] Small: a test that is being written stays when another tab is opened
- [x] Small: versions, compare and go back over MCP

## 2. More over AG-UI
- [x] `shows`: fields of the state (LangGraph, ADK, functions, programs), details of tools
- [x] `page_tools`, `context`
- [x] Tried with CopilotKit; what breaks is fixed; docs and the sample page
- [x] Small: a warning before a change of a graph breaks conversations that wait in it

## 3. Forms for objects
- [x] Settings: fields of `takes` and `returns`. Chat, **Try** and tests: fields instead of JSON
- [x] Small: what was recorded goes away by itself after some days

## 4. Packing
- [x] `dock build`, tried with Docker; `PORT` of Cloud Run; docs
- [x] Small: an image with Node and the coding agents
- [x] Small: files for Aegra and LangGraph's own server
- [x] Small: OpenTelemetry, off by default

## 5. Files
- [ ] To the agent: message, limits, storage, contract, all kinds
- [ ] On the page: clip, drop, paste, previews, checkboxes in Settings
- [ ] Back from the agent: event, functions for each language, pictures and downloads in the chat
- [ ] Over plain JSON and AG-UI; between agents that call each other
- [ ] Guide and an example

## 6. End
- [ ] All tests, page clicked through in light, dark and narrow, docs, backlog, merge into `develop`, report. No push
