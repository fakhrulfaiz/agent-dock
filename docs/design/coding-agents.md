# Coding agents

Status: built. Part 2 of [core.md](core.md). For people who build agent-dock.

**Goal:** a coding agent the person already has, such as OpenCode, tied to one folder, with the same chat, history, Stop button and
address as every other agent. It works without Agentry. Behind Agentry it is one more agent under its own name.

**Not goals:** a sign-in of our own to these programs, a sandbox (part 5), files and pictures in messages, any command as
the program (part 3).

## Ways to build it

| | For | Against |
|---|---|---|
| **One adapter for the Agent Client Protocol** (chosen) | One way for all. Permission requests, resuming and models are part of the protocol | Some programs need a small extra program |
| Each program's own output format | No extra programs | Code for each, and no answer to a permission request in the middle of a run |
| Leave it to Agentry | Nothing to build | Nothing for people without Agentry, or for their own apps |

## What a person writes

```yaml
name: Repo helper
framework: acp
program: opencode          # opencode, codex, claude, gemini or pi
folder: ~/code/my-app      # without it: `work` in the agent's own folder
```

`entry`, `input` and `output` are not used. `model` and `models` are names the program knows; without them it uses its own choice.
`env` works as for every agent. `folder` must exist, and cannot be the agents folder or the state folder of agent-dock, or a folder
that contains one of them.

## The programs

| `program` | Starts | Needs |
|---|---|---|
| `opencode` | `opencode acp` | OpenCode |
| `codex` | `codex-acp` | `@agentclientprotocol/codex-acp` |
| `claude` | `claude-agent-acp` | `@agentclientprotocol/claude-agent-acp` |
| `gemini` | `gemini --acp` | Gemini CLI |
| `pi` | `pi-acp` | Pi and `pi-acp`, which its author calls an early version |

The programs are looked for on the `PATH` of the service. When one is missing, the agent is not ready and the page shows the command
that installs it. On the page a person can have it installed (`programs.py`): from npm, in a pinned version, into `programs/` of the state folder. Nothing is downloaded unless they press the button. On Windows the `.cmd` files of npm must be found
too, and started without passing text of a person through a shell.

**Signing in** happens in the program itself. For Claude and Codex the page can start it (`signing.py`): the unchanged program runs `auth login`,
and we give it a `BROWSER` that only writes down the address it wants to open, so that the page can open it in a tab. On Windows the program
opens the browser itself. The maker's page sends the browser back to a port of the program, so no code or token passes
through agent-dock, and there is no field to paste one. Whether it worked is seen from the file the program keeps, which is never read. One sign-in at a
time for each program, for ten minutes. A browser on another computer cannot reach that port and gets the command for a terminal. The guide links to
[Anthropic's rules](https://code.claude.com/docs/en/legal-and-compliance) for plans.

## Permissions

- A `session/request_permission` becomes a question: what the program wants to do, and its own choices by name. The answer continues
  that exact action.
- The answer must be the name or number of a choice. `yes` and `no` mean "allow once" and "reject once" when there is one such
  choice. Anything else asks again. Nothing unclear counts as yes.
- The process has to stay alive while it waits. After 30 minutes the request is refused and the run fails with "Nobody answered".
  When the service stops, the same happens, and the message says so at the next start.
- These programs start in a mode that decides for the person: OpenCode allows everything, Claude and Codex judge for themselves. So
  agent-dock sets the mode that asks, before every message: `default` for Claude and Gemini, `read-only` for Codex. With `asks: commands`,
  and for a copy in Ask, it is the mode that edits without asking: `acceptEdits`, `autoEdit`, `workspace-write`. OpenCode has no
  such mode and gets rules in `OPENCODE_CONFIG_CONTENT`, also for its agent `build`, as rules of a project would win otherwise.
  When the mode cannot be set, the message fails: agent-dock does not go on without it.
- What the person allowed in the program's own settings is not asked, except for OpenCode. The guide says so.

**Pi has no permission requests.** It changes files and runs commands without asking. An agent with `program: pi` therefore needs
`asks: never` in `agent.yaml`, and is not ready without it. The page always shows "Does not ask before it acts" on such an agent.
`asks: never` is refused for the other programs: agent-dock does not switch off their questions.

There is no sandbox yet. The page and the guide say for every coding agent: it starts in this folder, but can change whatever you can.

## Conversations and runs

- One conversation is one session of the program, which saves it itself. agent-dock keeps only its id. The next message resumes it
  with `session/resume`, or `session/load` when there is no `resume`; what `load` replays is not shown again.
- When the program no longer has the session, the run fails and says that a new conversation is needed. It does not start afresh
  in silence.
- One message at a time for each agent, also while a question is open, so that two conversations do not change the same files at once.
  Others wait and are shown as queued. Two agents with the same folder are the person's own choice; `dock check` warns.
- A plan and tool calls are steps, by the title the program gives. Text is streamed. Thoughts are not shown.
- Stop sends `session/cancel`, waits up to 5 seconds, then ends the process and everything it started.

## In the code

- `kinds/acp.py`: the table of programs, `check`, and `processes=1`. `worker/_dock_acp.py`: the adapter, with the standard library
  only, in the Python of agent-dock.
- Abilities: `stream`, `steps`, `ask`, `models`, `keeps`, `usage` when reported. Not `shared`, not `picture`.
- New in the contract: the ability `waits`: a question holds its process. After an `interrupt` the service keeps the process and
  sends the answer as the next `run` to it. All other kinds go on as today.
- The agent offers the program neither files nor a terminal of its own, so the program uses its own tools.
- `inside` gets `program`, `folder` and `asks`. A question has `metadata.ask` beside its text, for buttons. Clients that do not know it
  go on as before.

## Tests

A fake program in Python that speaks the protocol and follows the message, as in `tests/samples.py`. It joins the shared tests. Also: allow,
reject, an unclear answer, nobody answers, a restart while waiting, a lost session, one message at a time, a missing program, Pi
without `asks: never`. No model is called. By hand, only when the person agrees to the cost: one real message to each installed program.

## Order

1. The adapter, `waits`, and OpenCode.
2. Pi, with `asks: never`.
3. Codex, Claude and Gemini: a line each in the table, tried by hand.
4. The form on the page and the guide.
