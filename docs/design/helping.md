# Help from coding agents

For people who build agent-dock. What a person can do is in [the web page](../admin-page.md#ask-a-coding-agent) and in
[Connect a coding agent](../connect-a-coding-agent.md).

## Inside: Ask

- A coding agent never works on the agent itself. `helper.py` copies the agent's files to `state/ask/<id>/work`, and the person saves the
  differences. Only what `files.py` lets through is copied, so no keys, `.env` or hidden files.
- It is an ordinary coding agent: the same adapter, executor, ledger and pool, with a second `Settings` (`state/ask`, `state/ask-state`).
  The executor gets the agent from `Helper.load` instead of from an `agent.yaml`. Its runs are therefore not among the agent's own.
- In the copy it may edit without asking. What else goes without asking is in [Decides itself](#decides-itself). Programs that never ask, such as Pi,
  are not offered.
- What a program offers (models, efforts, commands, whether it plans) is only known once it runs. `POST /agents/<id>/ask/look` starts it and asks; `ask-state/.offers.json`
  remembers it for each program, with and without the person's own setup.
- A command has to stay the first thing in a message. So the rules come after it, and with commands of the program itself, such as `/compact`, they wait for the next message (`untold` in the table of sessions).
- `about.json` holds the version each file had when it was copied. Before each message, files nobody changed are brought up to date. A file
  that both sides changed is a clash: nothing is saved until the person starts over.
- `POST /agents/<id>/ask/save` takes the versions that were shown, before and after. Anything else answers 409.
- The copy has no `tests.yaml` and no `test-files`, except when the agent has none and the coding agent writes the first ones. Coding agents bend code to tests they can read.
- Loading the copy runs code the person may not have read. So it is a button, not something that happens by itself. **Improve** is one yes for several rounds, and says so.
- Improve lives in the page (`web/src/lib/improve.ts`), as a round is only what a person could press: a message in Ask, a check and a try. So everything is seen in the
  conversation, and a question of the coding agent waits for the person. The service only remembers the best copy (`Helper.mark`) and goes back to it (`Helper.back`).
- A round counts by the number of tests that pass, then by the number of tries. The coding agent never decides whether it helped.
- What a kept-back test says goes to no coding agent: not in a request, not from `connect.py`.

## Decides itself

A person who must answer for every `cat` stops reading the questions. So Ask starts with **Decides itself**; **Asks me** is the way it was before,
where every command and web page is asked. The choice is kept per agent in `about.json` (`asks_me`). Each program gets the most careful automatic way it
has, and never one that skips all checks without walls (`bypassPermissions`, `--yolo`, `danger-full-access`).

| Program | What it gets | What then asks |
|---|---|---|
| Claude | its mode `auto`, where a model of its own judges each action (else `acceptEdits`, when the model or the account has no `auto`), and its own sandbox around commands (Linux with bubblewrap and socat, macOS): writes only the copy and the scratch folder, no reading of keys and sign-ins, only package sites on the network. `ask` rules for sudo, git push, publishing, `gh` and reading `.env` | What its judge finds risky, what has to leave the sandbox, the rules |
| Codex | its mode `agent` (**Auto review**): its sandbox for the workspace without network, and a reviewer of its own for what goes beyond (else `workspace-write`) | What the reviewer does not let through |
| OpenCode | edits without asking, and agent-dock's rules below | All that the rules do not call harmless |
| Gemini CLI | `autoEdit`, and the same rules. It does not send the command itself, only a title, so commands and web pages stay asked; reading and searching do not | Commands, web pages |
| Pi | not offered, as it never asks | |
| an agent of the person with `runs_in: fence` | every request is answered with yes: the fence is the wall, and it asks about sites itself | A change of mode, sites |

The rules (`worker/_dock_ask.py`) answer with yes once, never "don't ask again": reading and searching in the copy, the scratch folder and libraries;
edits there; public web pages with a short address; lines made only of a few commands that read, or that write inside those two folders. A file whose
name says that it holds keys, a variable or `$(…)`, a heredoc, another program, or a script that runs is asked. A script or a test run can do
anything, and only walls can judge that. What goes by itself still shows as a step in the chat.

The scratch folder is `state/ask/<id>/scratch` (`DOCK_SCRATCH`; uv's cache and environment are set to it).

Not done: putting every coding agent behind our own fence. It would give one rule for all of them, but its sign-in file is mounted alone and a renewal
may fail, which would sign the person out; it loses the person's own setup; and there is no fence on Windows. It waits until each program is tried there.

## What it is told

The prompt has our rules, the general skill, and in full the skills of the agent frameworks that the code really uses (`knowledge.used_by`: imports,
else the packages of pyproject.toml). agent.yaml may name another, and an agent that does not load still needs the right one. Two or more are given only
when the code uses two, such as a Python function around a graph. The other skills are files in the scratch folder, named in the prompt, so it stays
small. There is no skill for web frameworks: the agent is the graph, and agent-dock is what offers it. The prompt goes with the first message, the same
to every program and also without the person's own setup. It also says where the installed packages are, to search there instead of guessing.

## Outside: MCP

- `connect.py` calls the service's own routes in the same process. It has no other way to an agent, so every rule of the page holds.
- Each request stands alone (`stateless`), so clients survive a restart of the service.
- Tools that write are only there with `DOCK_EDIT=1`.

## Knowledge

- `src/dock/skills/` is the one place that says how agents are made. Ask, the MCP server and `dock skills` all read it. A test checks that each
  framework has a skill that names its packages.
- `knowledge.py` reads the official lists of pages (`docs` in each entry of `kinds/`). Words are compared here; only addresses of pages go out.
  Context7 gets the question, so a person has to turn it on.

## A folder

`bring.py` copies a folder and guesses `framework` and `entry` from the code without running it. The guess may be wrong; loading shows it.

- `least` of each kind is the oldest version that its adapter works with. Ours is added as a range from there, so that uv can take what the other packages need.
- `made_by` of each kind says which packages and names make its entry. `langgraph.json` wins, as it says what LangGraph's own server would run.
- The graph before `.compile()` is preferred, as only that can be changed on the picture. Not when it was compiled with `interrupt_before`: leaving that out
  would do without asking what its author wanted a yes for. So the compiled one is named, and does not load.
- Keys in `.env.example` are only told, not put into `env`: such files list one for each provider, and most are not needed.

## A Git address

`repositories.py` gets one commit with the Git of the computer (`fetch --depth 1`), into `brought` in the state folder. The person's own settings of Git hold, as their
sign-in is there. What could run something from the repository is off: hooks, links, submodules, LFS and every protocol but the one of the address. Git asks nothing
on a screen. Then `.git` goes, and `bring.py` makes the agent in a second folder, so what a person sees is what they will get: `agent.yaml` as it is guessed, and the packages
with ours added. `POST /bring` makes it again from the same commit, never from the address, which could give other code by then.

The first line of `agent.yaml` has the whole commit and what was asked for. `newer.py` reads it, fetches that commit and the newest one, and makes both into an agent
the same way. So the packages we add ourselves are no difference. `git merge-file` puts both changes of a file together. Nothing is kept between looking and taking:
taking looks again, and is refused when a commit or a file is not as it was shown.

A server's coding agent gets the same three steps as tools. That it asks the person first is only told to it, but nothing is run before `check_agent`.

## Without the person's own setup

A coding agent reads its skills, plugins, connected tools and instructions again at every step. For a change to one agent that is most of what it
reads, and skills can also make it do something else than asked. So Ask starts it without them (`kinds/trimming.py`), each program in its own way:
Claude with `settingSources: []`, only the MCP servers we name and a short list of tools; Codex with `CODEX_CONFIG`, which turns off features and each
MCP server of its `config.toml`; OpenCode with an empty `OPENCODE_CONFIG_DIR`; Gemini CLI with `--extensions none`. The model and the providers are
read from the person's settings and passed on, as another model could cost more. Nothing is written there. One word as an answer took 24,609 tokens
with the setup of one person and 9,723 without it (Claude), and 11,218 and 5,858 (OpenCode).
