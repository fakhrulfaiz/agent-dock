# Coding agents

A coding agent you already use, such as OpenCode or Claude, tied to one folder. You talk to it on the page, from your app or from
Agentry, like any other agent. It reads and changes files in its folder and runs commands, and asks you first.

```yaml
name: Repo helper
framework: acp
program: opencode
folder: ~/code/my-app
```

That is the whole agent: an `agent.yaml` in a folder under `agents`, without code. You can also make it on the page, under
**New** and **Coding agent**.

## The programs

Choose **New**, **Coding agent** and the program. If it is missing, the page has an **Install** button. agent-dock then gets it from
npm, in a version it was written for, and keeps it in `programs` in its state folder. It takes up to about 500 MB, and nothing else on the computer changes. This needs
[Node.js](https://nodejs.org) 22.19 or newer. A program you installed yourself is used first.

| `program` | Sign in | To install it yourself |
|---|---|---|
| `claude` | **Sign in** on the page (`claude auth login`), or an API key in the form | `npm install -g @agentclientprotocol/claude-agent-acp` |
| `gemini` | Start `gemini` once, or paste an API key in the form | `npm install -g @google/gemini-cli` |
| `opencode` | `opencode auth login` | `curl -fsSL https://opencode.ai/install \| bash` |
| `codex` | **Sign in** on the page (`codex login`) | `npm install -g @agentclientprotocol/codex-acp`, and [Codex](https://developers.openai.com/codex) to sign in |
| `pi` | Start `pi` and type `/login` | `npm install -g @earendil-works/pi-coding-agent pi-acp` |

### Signing in

For Claude and Codex, press **Sign in** when you make the agent, in **Keys and accounts**, or above an agent that nobody has signed in for. agent-dock starts the
sign-in of the program itself, and its own page opens in a new tab. When you finish there, the page of agent-dock says **Signed in**. If you already use
Claude Code or Codex on this computer, you are signed in and see no button.

The browser must be on the same computer as agent-dock. If it is not, the page shows a command to run in a terminal there. The other programs are
always signed in to with their command, once. For a program that agent-dock installed, the page shows the command with its full path.
An API key is one of the [keys](keys.md) of agent-dock. In `agent.yaml` it is `env: [ANTHROPIC_API_KEY]` or `env: [GEMINI_API_KEY]`.

agent-dock also looks for programs on the `PATH` it was started with. If one is missing, the page says which.

agent-dock has no sign-in of its own for Claude: the button only starts the one of Claude Code, and agent-dock never sees your password, code or token. With **My own Claude Code sign-in** the agent runs Claude Code as
you signed in to it, and uses your plan. Anthropic's [rules](https://code.claude.com/docs/en/legal-and-compliance)
allow signing in to Claude Code with your own plan, and ask for an API key in products made for others. For agents that other people use, take a key.

### Several accounts

An agent can use your work account and another your own. Choose **Another account…** in the form and give it a name, such as `work`. Then press
**Sign in** and choose that account in the browser. If the browser is already signed in to another one, change it there first. Other
agents can then choose the same account. This works for Claude and Codex.

In `agent.yaml` it is `account: work`, and **Settings** has it too. The sign-in is kept by the program in a folder of its own, here
`~/.claude-work` or `~/.codex-work`. agent-dock looks only whether it is there and never reads it. Settings and earlier conversations of the
program are separate for each account, so start a new conversation after a change.

The programs are made by others and change often. `pi-acp` is an early version, by its author's own words.

## The folder

- The agent starts in `folder`. It must exist. `~` is your home folder, and other paths start at the agent's own folder.
- On the page, **Choose…** lists the folders of the computer agent-dock runs on. The full path is always shown below the field.
- Without `folder`, the agent gets an empty folder `work` in its own folder.
- It cannot be the `agents` or `state` folder, or a folder that contains one of them.

**It is not in a sandbox**, unless you [put it in one](sandbox.md#coding-agents). The agent starts in this folder, but it can reach everything you can. Read what it asks before you say yes.

## Permission

Before it changes a file or runs a command, the agent stops and asks:

```
OpenCode asks for permission:
npm test

1. Allow once
2. Always allow
3. Reject
```

On the page you get a button for each choice, and for a file you see the lines that change before you decide.
Elsewhere, answer with the number or the name. `yes` allows it once and `no` refuses it. Anything else asks again and allows nothing.

agent-dock switches each program to its mode that asks, also when you use another mode in your terminal. What is still not asked:

- Reading and searching in the folder. Codex also runs commands in its own read-only sandbox without asking.
- Tools of [MCP servers](mcp-servers.md) that you set to **Allow**. Those on **Ask first** are asked about once, by agent-dock.
- What you allowed earlier with "Always allow", or in the program's own settings. OpenCode's own rules do not count here: it
  asks anyway.

If nobody answers within 30 minutes, nothing happens and the message ends with "Nobody answered". Change the time with
[`DOCK_ANSWER_MINUTES`](settings.md). The same happens when agent-dock stops while a question is open.

### Fewer questions

Choose **Change files in this folder without asking me** when you make the agent, or **Only before commands** in **Settings**. In `agent.yaml` it is
`asks: commands`. Files outside the folder are still asked for. Codex then also runs commands without asking when they stay in its sandbox: they can
write only in the folder and in temporary folders, and have no network. Look at what changed under **Work**, or with git.
Gemini CLI does this only in a folder that you trust: start `gemini` there once in a terminal and say yes.

**Always allow** in a question allows the same kind of action for the rest of that conversation.

### Pi does not ask

Pi has no permission questions. It changes files and runs commands at once. To use it, say that you accept this:

```yaml
framework: acp
program: pi
asks: never
folder: ~/code/scratch
```

Without `asks: never` the agent does not run. The other programs do not take `never`. The page always shows that it does not ask.

## Conversations

- The program saves each conversation itself, and it goes on after a restart. If it no longer has one, or you changed `folder`,
  the agent says so, and you start a new conversation.
- An agent works on one message at a time, so that two conversations do not change the same files at once. This also holds while a
  question is open. Other messages wait.
- Two agents with the same folder can get in each other's way. The page and `dock check` warn about it.
- The tab **Work** shows the files it changed in this conversation, its plan, and each step with its command and output. Later you find
  the same under **Runs**. Very long changes and outputs are cut, and the page says so.
- **Stop** ends the work and everything the agent started. Changes it already made stay.

## Files

The agent gets the path of each [file](files.md) you send, and reads it there. Short text files are in the message too, and pictures when the program says that it takes them.

## Models

The chat has a list of the models the program knows, with a search. Until you choose one, the program's own choice is used, or
**Default model** from Settings (`model` in `agent.yaml`).

- To offer only a few, write them in `models`, for example `models: [deepseek/deepseek-flash]`. The same list is in **Ask**, where **Set up** uses it too, and in Agentry when it has at most 40 models; for more, write the ones you want in `models`.
- Claude keeps to the model that is chosen: its advisor, which may ask a stronger one by itself, is off.
- After you sign in to another provider, press **⋯** and **Load again** to read the list again.
- **Effort** beside it is how hard the model thinks, when the program has that choice.

## Commands, questions and subagents

- Type `/` in the chat for the commands and skills of the program. Other apps send them as the message, such as `/compact`.
- When the program asks you something with choices, they come one question after the other. Answer with the number or the name, with several as `1, 3`, or in your own words where it allows that.
- A subagent is one step, with its own steps inside. The reply has only what the main agent says.
- Claude waits for its subagents and commands: work in the background is off, as nobody would see what comes after the reply.
- Another app can send `metadata.settings` with a message: `{"effort": "high", "plan": true}`. With `plan` it asks with its plan first.
- Gemini CLI does not tell its models, so there is no list for it, and its model is chosen in its own settings.

## Cost

When the program reports it, you see under each reply what the message cost and how full the conversation is, such as `$0.02 · context 34%`. Press that line to see the tokens. **Runs** has
the cost of each message, also of those that failed or were stopped.

The tokens are those of all steps together. For each step the model reads the whole conversation again, with the instructions, skills and tools that you set up
in the program, so even a small question can show 100K. Most of it comes from a cache at a much lower price: `32K + 79.5K cached tokens in` means that 32K were new.

The numbers come from the program, not from agent-dock. With a subscription the amount can be zero or an estimate; it is not a bill. When a conversation
is nearly full, start a new one. A conversation from before agent-dock knew costs shows none for its next message.

## What is not supported

- **Giving files back** with Pi, which does not use the tools of agent-dock. What it writes is in its folder.
- **Updating** the programs, or signing in on the page to OpenCode, Gemini CLI and Pi. Gemini CLI also takes an API key there.
