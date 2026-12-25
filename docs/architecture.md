# Architecture

## The parts

```mermaid
flowchart TB
  subgraph clients [Who talks to it]
    page[Web page]
    app[Your app]
    agentry["Agentry<br/>with the plugin"]
  end
  subgraph service [The agent-dock service]
    http["HTTP and A2A<br/>checks the token"]
    exec["Runs<br/>one at a time per conversation"]
    pool["Processes<br/>started when needed"]
  end
  subgraph processes [Agent processes]
    graph1["LangGraph agent<br/>one process, many conversations"]
    crew1["CrewAI agent<br/>one process per running crew"]
    fun1["Python function<br/>one process per running message"]
  end
  state[(state folder)]
  page --> http
  app --> http
  agentry --> http
  http --> exec --> pool
  pool <--> graph1
  pool <--> crew1
  pool <--> fun1
  exec --> state
  graph1 --> state
```

The service receives messages and keeps the books. It never loads your code. Each agent runs in a
process of its own, with the Python packages from its own `pyproject.toml`, and exchanges short JSON
messages with the service. So a crash or a package conflict in one agent does not touch the others.

## One message from start to end

```mermaid
sequenceDiagram
  participant C as Client
  participant S as agent-dock
  participant P as Agent process
  participant M as Model
  C->>S: Message with contextId and messageId
  S-->>C: Task id
  opt No process yet
    S->>P: Install packages, start, load the code
  end
  S->>S: Note the message id
  S->>P: Run
  P-->>S: Step
  S-->>C: Step
  P->>M: Prompt
  M-->>P: Reply, word by word
  P-->>S: Text
  S-->>C: Text
  P-->>S: Done, with token counts
  S-->>C: Completed
```

The connection only carries the news. If it drops, the run goes on, and the client can ask for the
result later.

How apps get in is in [Use it from your app](use-from-your-app.md): plain JSON, AG-UI and A2A all start the same run.

## A question

A LangGraph agent can pause and ask. Nothing keeps running while it waits: the state is on disk, and
the answer may come after a restart.

```mermaid
sequenceDiagram
  participant C as Client
  participant S as agent-dock
  participant P as Agent process
  C->>S: Taxi 30 USD
  S->>P: Run
  P->>P: Save the state
  P-->>S: Question
  S-->>C: Input required: Approve this expense?
  Note over C,P: Minutes or days
  C->>S: yes
  S->>P: Continue with the answer
  P->>P: Load the state
  P-->>S: Done
  S-->>C: Completed: Approved
```

## Stop

```mermaid
flowchart TB
  stop[Stop] --> which{Which framework?}
  which -->|"CrewAI, Python function"| kill["End the process of this run<br/>others go on"]
  which -->|"LangGraph, coding agent"| ask[Ask the run to stop]
  ask --> done{Stopped within 5 seconds?}
  done -->|Yes| ok[Other conversations go on]
  done -->|No| killall["End the agent's process<br/>and its other running work"]
  kill --> free[The conversation takes the next message]
  ok --> free
  killall --> free
```

A crew, or a function that blocks, cannot be interrupted from inside. That is why each of their runs has its own process.

## Processes

A process starts with an agent's first message and stays for the next ones. After 15 minutes without
work it is closed. A LangGraph agent has one process for all its conversations. A CrewAI agent or a
Python function has as many as it has messages to work on, up to 4, and keeps idle ones ready for the next message.

A coding agent has one process for one message at a time. When it asks for permission, that process stays and waits for the answer, for
up to 30 minutes. A question of a LangGraph agent is saved instead and needs no process.

When a Python, YAML or TOML file of an agent changes, the next message starts a new process with the new code.
The old one finishes its work and closes.

A process never outlives the service, even when the service is killed. Whatever an agent started ends with it.
On Linux each agent has a process group and notices when the service is gone. On Windows it is in a job object,
which Windows itself ends together with the service. No windows open.

On Windows, files in use cannot be replaced. If you change an agent's packages while it works, the next message
waits up to a minute for that work to end before the new packages are installed.

To draw a graph on the page, the service starts the agent once in a separate process, asks what is inside, and
closes it. No model is called for this. Keys that are not set get a stand-in value there, so that you can look at an
agent before you have a key.

## Saved state

Everything is in the `state` folder, separately for each agent:

- **Conversations** of LangGraph agents: the graph's state after each step.
- **Conversations** of coding agents: only which one belongs to which. The program saves the rest in its own place.
- **Conversations** with Python functions: each message that was answered, with its reply.
- **Tasks**: each message, how it ended and its reply.
- **Message ids** that were accepted, and how their runs ended.
- **Apps**: their names, agents and the fingerprint of each token, in one file for all agents.
- **Runs**: the last 200 with their message, steps and files. Of older ones the reply, the result, who sent the message, the time, the tokens and the cost.
- **Files** that came with messages and that agents gave, as long as the run they belong to.
- **CrewAI's files**, such as a crew's memory.

The files are SQLite databases. To make a backup, stop the service and copy the folder. If the service
stops in the middle of a run, that run is marked as failed at the next start. It is not repeated.

## Repeated messages

Networks drop, and clients try again. For an agent that sends an email, running twice would be bad. So the
service notes the id of each message before the agent sees it. When the same id arrives again in the same
conversation, the service answers with the earlier result and does not start the agent.

## Why your agent is a "model" in Agentry

The [plugin](connect-to-agentry.md) presents each agent to Agentry as a model from a provider called
`dock`. Everything in Agentry that can use a model can then use your agent: chats, bots, schedules and
delegation all work, with no special case for agents from outside.

There is one difference from a real model. A model is sent the whole conversation each time. Your agent
keeps its own, so the plugin sends only the new messages, under the id of the Agentry chat.
