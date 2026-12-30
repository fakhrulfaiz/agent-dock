# The web page

agent-dock has a web page of its own. Start the service and open <http://127.0.0.1:8790>.

Sign in with the value of `DOCK_TOKEN`. The browser keeps it until you close the tab or sign out.

![A graph while it works](images/graph.png)

Your agents are on the left, the open agent is in the middle, and the chat is on the right. Drag the
line beside the chat to make it wider, up to half of the space, or hide it. On a small screen you see one of the three at a time.

The logo of an agent says what it is made with. To find one, type in **Search agents**, or click a logo above the list to see
only that framework. The button in the search box groups the list by framework or by state, and shows only the agents that
need you, work or are ready. Click the name of a group to fold it.

Each agent has a state. **Needs a key** means that an environment variable from its `env` list has no
value. **Failed** means that its code does not load. **Waiting for you** means that it asked a question.

Below the list are [**Activity**](#activity), [**Keys and accounts**](keys.md#on-the-page) and [**Connect other apps**](connect-a-coding-agent.md), where you also make a [token for your own app](use-from-your-app.md#a-token-for-your-app). The number
beside **Keys and accounts** says how many agents need a key.

The page is light or dark as your computer is. **Dark** or **Light** at the bottom changes that for this browser.

**Load again**, under **⋯** above an agent, reads the agent's files again and tries to load it.

## Chat

Enter sends a message, Shift+Enter starts a new line. You see each step as it happens, then the reply
and the number of tokens, if the agent reports it. A [coding agent](coding-agents.md#cost) can also show what the message cost and how full the
conversation is, and other agents show the cost when you set the [price of their model](limits.md#prices). Replies can use Markdown. Pictures in them are not loaded. When an agent asks a question, your next message is
the answer. If the agent offers several models, choose one under the message box.

The paper clip adds [files](files.md). You can also drop them on the chat or paste a screenshot.

An agent that [takes an object](agent-yaml.md#json-in-and-out) has a field for each part of it in place of the message box. **Write JSON** shows the text that is sent.

A message that you send while the agent works waits above the box and goes when the agent is done, one after the other. **Send now** stops the work and sends it at once;
you can also change it or remove it. After a stop, an error or a question it waits until you send it. Closing the tab forgets what waits. It is the same in [Ask](#ask-a-coding-agent),
where it goes after the last try of a repair.

**Stop** ends the work. **+** starts a new conversation. A reload keeps the conversation until you close the tab. Work goes
on meanwhile.

A [coding agent](coding-agents.md) that waits for an answer takes no other message until then. The page tells you when the question is in another conversation:
**Open it** to answer, or **Stop it**.

## Graph

For a LangGraph agent this is its real graph, read from your code. A dashed arrow is taken only sometimes, with the
name of the choice on it. A graph inside the graph is drawn as a box around its own nodes. For a crew you see the
members and their tasks, in order. A Google ADK or Pydantic AI agent shows its agents, their tools, and who hands over to whom. Other agents have no graph, and show [Work](#work) in its place.

Turn the wheel to zoom and drag to move. A small map then shows where you are, and the button with four corners shows the whole graph.
Until you move it, a large graph follows the nodes that work.

During a run the nodes light up, and show how long they took and which one failed or waits for an answer.
Work started by another app is shown too.

Click a node to look inside, or go to it with Tab and press Enter. The arrows at the top make the panel as wide as the graph. Escape closes it. First you see what it did in this run:
how long it took, tries that failed, and the line of an error. A node that runs several times at once shows each one, with what it was given. Below that:

- a function: its code, and the prompts it uses
- a tools node: each tool with its description and arguments. MCP servers in the code are there too, with what they need, and **Show tools** asks them
- an agent: its instructions and its model
- a crew member: role, goal, backstory, model and tools
- a task: description, expected output, who does it and which results it gets

With [editing](#editing) you can also [change the picture](#change-the-picture).

Prompts are shown when they can be read from the code: a text in the node itself, or a named constant it
uses. A prompt that is put together while the agent runs is not shown. Look in **Code** for it.

## Work

For Python functions and coding agents: each step of this conversation, newest message first. For a [coding agent](coding-agents.md) also
the files it changed, its plan, and the commands with their output. Click a line to open it.

## Code

The agent's files in their folders. Click a folder to close it, or its **+** to make a file in it. **New file** also takes a path such as
`tools/search.py`, and makes the folder. Without [editing](#editing) you can only read them. Files with keys, databases,
names that start with a dot, and files over 512 KB are left out.

Ctrl+B (Cmd+B on a Mac), or the button before the file's name, hides the files and shows them again. The browser remembers it.

The editor knows the agent:

- **A step's name above its function.** Click it to see the step on the graph. From the graph, the file name beside a step leads back.
- **The line that failed** is marked, when the agent does not load, or when a run that you opened from **Runs** failed there.
- **Ask about this** comes up when you select some lines. It opens [Ask](#ask-a-coding-agent) with those lines, and you write what about them.
- **Suggestions** while you type: names in the file, and for LangGraph the fields of the state in `state["…"]` and the nodes in `add_edge("…")`.
- **Show what I changed** (the button with + and −) compares with the saved file.

Ctrl+F searches, Ctrl+Z takes back, Ctrl+S saves. Tab moves the code in. To leave the editor with the keyboard, press Escape and then Tab.

## Runs

The messages to this agent, from any app, the latest first: when, the result, how long it took, tokens, cost and model.
Messages of one conversation are together. Older ones come when you scroll down.

The last 200 are kept with their message, steps and files. Of older ones only the reply, the result and the numbers are left.

### Find a run

**Search** finds runs that have all the words you type, in the message or in the reply. Of older runs only the reply can be found.

You can also choose the result and the time. The button beside it has the model, the [version](tests.md#versions) of the code, and who sent the message: this page, an app by the name of its
token, another agent, or a program over A2A, JSON, AG-UI or MCP. Only what occurs in the runs of this agent can be chosen. **Not known** are runs from before agent-dock kept this.

What you choose is in the address of the page, so you can keep it as a bookmark, and a reload shows the same.

### Totals

Above the list is what the runs you chose come to:

- **Failed**: the share of the runs that have ended.
- **Half took under** and **95% took under**: the time the agent worked on one message. The time a question waits for you does not count, as your answer is a message of its own. The time a message waits
  for its turn does not count either. The time the agent waits for another agent that it asked does.
- **Tokens** and **Cost**, as far as they are known. The cost of a run is known when its model had a [price](limits.md#prices) at that time, or when the agent said it. **3 runs not known** means that these are not in the sum.
- Runs and cost of each day, in the time zone of your browser. Point at a bar for its numbers, or go there with Tab and the arrow keys. The striped part failed. With **All time** you see the last 90 days, and the numbers beside the bars are of all runs.

Runs that an older agent-dock had already shortened have no time, tokens or cost. They count as not known.

### Look at a run

Open one to see its steps, and the calls of models and tools in them, with the time each took. Press one to read [what went in and what came out](agent-yaml.md#what-goes-in-and-out-of-steps).
While the agent still works, they come in one by one. **Run** at the top is the message and the reply. The arrow keys go up and down, and fold a step. The second button above the list shows the steps along the time they took. **JSON** shows a side as it was sent.

- **Show on graph** (icon) paints the run onto the graph.
- **Open conversation**, or **Answer**, shows its messages in the chat, so you can go on from there.
- **Run again** sends the same message in a new conversation.
- **Run again from here**, at a step, runs that step and those after it again. **Edit**, beside **State**, changes the state after a step and goes on from there (LangGraph). See [Run again from a step](run-again.md).
- **Repair**, or **This is wrong**, asks a coding agent to find out why. **Keep as test** keeps the message. The dumbbell plays the run again with the answers it got: free, and no tool runs. See [Repair and test an agent](tests.md).

Most of this needs the message, so an older run has only its reply.

### Over HTTP

With `DOCK_TOKEN`. The [token of an app](use-from-your-app.md#a-token-for-your-app) sees no runs.

| Address | Answer |
|---|---|
| `GET /agents/<id>/runs` | `runs`, the latest first, and `more`: whether older ones match too |
| `GET /agents/<id>/runs/totals` | `totals`, `days`, and `choices`: what the filters can be |
| `GET /agents/<id>/runs/<run>` | One run with all that is kept of it |
| `GET /agents/<id>/runs/<run>/trace` | `items`: its steps and the calls of models and tools, without their texts, and `live`: whether it still works |
| `GET /agents/<id>/runs/<run>/trace/<item>` | One of them, with `got` and `gave` |

Both of the first two take these, all optional:

| Parameter | Meaning |
|---|---|
| `q` | Words that must all be in the message or the reply |
| `status` | `running`, `completed`, `failed`, `cancelled`, `input_required` (waits for an answer) or `answered` |
| `model`, `version`, `from` | As in `choices` |
| `since` | Only runs that began at this time or later, in seconds since 1970 |
| `mark` | The `mark` of your last answer to the same question. When nothing changed since then, you get only `same` |

The list also takes `limit` (200, at most 1000), `before` (the id of a run: only older ones, for the next page) and `through` (the id of a run: at least down to this one). New runs do not move the pages.
The totals also take `days`: when each day begins, in seconds since 1970, with commas in between. Without it there are no numbers by day.

## Tests

Messages that the agent must always answer well, and a button that sends them all. **Compare** sends them to two versions or models. See [Tests](tests.md#tests).

## Versions

The code after each change, what is different, and going back. See [Versions](tests.md#versions).

## Settings

The fields of [`agent.yaml`](agent-yaml.md) and the packages.

**On a web page** says what [a page of your own](web-page.md) sees beside the reply, and what it can do for the agent.

**Files** turns on pictures and PDF files for an agent whose model can see them. See [Files and pictures](files.md).

**Environment variables** has a field for each name in `env`, and says which are missing. It opens by itself while one is missing. A key or a password
is never shown again; a plain value such as a model or a host is. **Optional** ones may stay empty: the code has its own value, which the field shows, or works without. **From agent.yaml** are plain values in the file, which a coding agent can fill in. It never sees or asks for your keys. A key of a known provider such as DeepSeek is shared by all agents; every other value
is for this agent only. **In the code** lists names that the code reads and `env` does not have, each with a button that adds it.

**Needs** shows [what the agent needs beside itself](needs.md), such as a database, starts it in Docker and leads to its own page. The tab **Data** shows [what it answers from](data.md).

**Web app** starts the [pages or the API](web-apps.md) that the agent's code brings. It lists what it found in the code before anything runs: what it is made with, the pages, and the addresses of the API. Enter the command, or keep the one suggested, and press **Start**. It shows
the address, the last lines of its log, and a switch that lets anyone with the address use it. With pages, the agent also gets an **App** tab.

**Skills** lists everything agent-dock teaches a coding agent about making agents. Open one to read it. Those marked **Used here** go along when you ask one to change this agent.

**Keys** shows which keys the agent uses, lets you give it another key for a name, and checks keys of providers. See [Keys](keys.md).

**Limits** says how long the agent may work, and how many tokens and how much money it may use. See [Limits](limits.md).

**Other agents** lets the agent ask other agents for help. See [Agents that ask other agents](other-agents.md).

**MCP servers** gives the agent tools of other programs, and says for each whether it asks you first. See [MCP servers](mcp-servers.md).

## Share

With [editing](#editing) on, the **Share** button above an agent opens a chat with it to other people: see [Share an agent](share.md).

## Publish

With [editing](#editing) on, **Publish**, under **⋯** above an agent, shows the commands that take it to a server: make an image, start it, and the three addresses it has there, for a chat on a web page (AG-UI),
other agents (A2A) and your own app (JSON). It names the agents that come along, the files that stay out, and the keys to set. You run the commands yourself, in a terminal. See
[Agents in an image](pack-agents.md).

For LangGraph there is also the command that writes only the code, for LangGraph's own server.

## Activity

What all your agents do. On top is what they work on now and the questions that wait for you. You can stop each.

**Recent messages** has the last 50 messages to any agent: the result, how long it took and the tokens. **Failed** shows only those that went
wrong, with the reason. Click a message to see its steps.

**Other errors** are those that belong to no message, such as code that does not load, since the service started. Full details of an error are in
the terminal where the service runs.

## Editing

You can make and change agents on the page. This is off until you start the service with:

```sh
DOCK_EDIT=1 uv run dock serve
```

```powershell
$env:DOCK_EDIT = "1"
uv run dock serve
```

Read [Security](security.md#editing-on-the-page) first. Whoever has the token can then run code as you.

### New agent

![The form for a new agent](images/new-agent.png)

Choose what it is made with. LangGraph, Deep Agents, CrewAI, Google ADK, Pydantic AI and the OpenAI Agents SDK can start from a form or from a little code:

- **LangGraph**, **Google ADK**, **Pydantic AI** and **OpenAI Agents SDK**: a prompt, a model and tools.
  For LangGraph you choose the **architecture**, the way the agent works: one of seven [architectures](#architectures).
- [**Deep Agents**](harness.md): a harness, with the same form and the folder it works in.
- **CrewAI**: members and tasks. Write `{message}` where the person's message belongs.
- **Coding agent**: a [program](coding-agents.md) such as OpenCode, and the folder it works in.
- [**Python**](python-agents.md): one small function that opens in Code.
- [**JavaScript** and **Go**](any-language.md): the same in another language, with a helper file.
- [**Somewhere else**](agents-elsewhere.md): an agent that already runs on another computer. You need its address.
- **Code I have**: [a folder with code](#code-you-already-have) that is already there, or a Git address.

Above the prompt, and above the members of a crew, are a few **examples**: research, support desk, questions about a document, meeting notes, and two crews. They fill in the form.
Read what they say and change it: the support desk, for one, knows only what you write into its prompt. For a flow that asks somebody for a yes, look at
[`agents/approve-expense`](../agents/approve-expense), and make a copy of it with **Duplicate** under its **Settings**.

**Key variable** is the name of an environment variable, not the key itself. Set the key
afterwards under **Settings**. With **OpenAI-compatible** you can use any service with the same API, also a model on
your own computer.

There are three tools to start with: the current time, a calculator, and one that fetches a web page.
That last one refuses addresses on your computer and your local network.

#### Architectures

With LangGraph you choose the way the agent works. They go from simple to complex, and more steps mean more calls to the model.

| Architecture | What it does | Good for | Calls of the model for one message |
| --- | --- | --- | --- |
| **ReAct** | The model uses tools until it can answer | Most agents | 1, and 1 more for each round of tools |
| **Reflection** | Writes, reviews, and writes again until the review passes | Answers that must meet rules | 2, and 2 more for each new draft |
| **Router** | One of three specialists answers: facts, writing or talk | Messages of different sorts | 2, and tools |
| **Plan-and-execute** | Lists the steps, does one at a time, and changes the list | Long tasks | 2 for each step, and 2 |
| **Parallel workers** | Splits the work, does the parts at the same time, and joins them | Several questions in one | 2, and 1 or more for each part |
| **Supervisor** | Gives tasks to workers that research, write and check | Larger work of several sorts | 1 for a simple message, else 2 or more for each task |
| **Hand-off** | Agents pass the conversation on, and the one who has it answers, also next time | A talk that changes topic | 1, and 1 more for each hand-over |

The **Prompt** says who the agent is; left empty, it is a plain one. Under the tools are the limits, so that no loop goes on for ever.
In the code they are the names in capitals at the top of `graph.py`, and each specialist or worker has its own prompt there too.

- **Reflection:** **What a good answer must have** is what the review looks at. After **Most drafts** you get the last one, reviewed or not.
- **Router:** only the facts specialist has the tools. A message it cannot place goes to talk.
- **Parallel workers:** a part that fails is named in the answer and the others stay. The graph shows no node for the tools, as each worker calls them itself.
- **Supervisor:** the workers see only their task and the reports, not the conversation. Only research has the tools.
- **Hand-off:** only facts has the tools. The graph has many lines, as every agent can pass to every other.

Each new agent has two tests under **Tests**. From the terminal: `uv run dock new reflection-langgraph my-agent`, and the same with
`router`, `plan-execute`, `parallel`, `supervisor` and `handoff`.

#### An agent that checks its answer

With LangGraph, Pydantic AI and CrewAI you can fill in **What must be right**, such as "at most five sentences, and every price has a currency". The model then reads
each answer again as a checker. When something is wrong, the answer goes back with the reason and is written again. A crew has this for each task.

**Most rounds** is how many drafts there may be of one answer. After the last one you get that draft, and below it what is still not right. Each draft and each check
asks the model once, so three rounds can cost six times as much as one answer.

The points and the number are at the top of the code as `POINTS` and `MOST_ROUNDS`. In a crew the points are with the task.

With LangGraph, the **Reflection** architecture does much the same. It differs in that the review sees the whole conversation, only the answer is
kept in it, and a last draft that did not pass comes without a note.

The checker is a model too, and can be wrong. When your own code can tell what is right, such as a sum or a date, use a **router** with your own function
[on the picture](#change-the-picture) instead.

#### What it writes

The form writes ordinary files in `agents/<folder>`. After that they are yours to change, here or in your
own editor.

#### Code you already have

Choose **Code I have**, then where the code is:

- **A folder here**: press **Choose…** and open the folder, or type its full path.
  Under **Its files** choose what happens to them:
  - **Copy**: agent-dock gets files of its own. Your folder stays as it is, and later changes in it do not count.
  - **Use this folder**: the code stays where it is. A change in your editor counts from the next message, and what you save in agent-dock changes your files. `agent.yaml`, tests,
    versions and packages stay with agent-dock, nothing is committed to Git, and deleting the agent leaves your folder alone. Works without a fence or a sandbox, and only while the
    folder is there. **Settings → Its folder** copies the files later. A [backup](docker.md#backup) does not have the code.
- **A Git address**, such as `https://github.com/someone/agents`: press **Look at it**. agent-dock gets the code and shows its files, the packages it installs,
  the keys it gets and the commands it runs. Click a file to read it. Nothing of it is installed or run before you press **Set up** later. When there are several agents
  in it, choose the folder of one.
- **A notebook**: choose a `.ipynb` file of the device you are on, also a phone. For one on GitHub, paste its own address under **A Git address**.

**Several agents in the code.** agent-dock reads who uses whom, and takes the one that leads: a graph with other agents as nodes, or that calls them in a node or a tool, or hands
over to them. A node that is a whole agent shows on the graph with its own nodes inside. When plain Python has them work in turn, in a function that takes one text, that function
answers, through a small file `dock_team.py`; then there is no graph. When some agents have nothing to do with the chosen one, a line above the graph lets you choose, and
**Settings**, **Entry** always does. Main agents come first, with how many others each uses and the file that runs it. The one that the web app of the project has work, such as `server.py`, is first: with old and new ones in the code, that is usually the right one. For a folder of examples, the choice is only a guess.

Unless you use the folder itself, agent-dock copies the files into `agents` and the original stays as it is. **Set up** installs its packages and runs its code as you, so do that only
with code you trust. `.env` files, keys, databases and hidden files are left out.

The new agent is **Not set up**: you can read its code and settings, and nothing of it is installed or run. **Set up** installs its packages and loads it. When it
loads, or only keys and other values are missing, that is all, and no model is asked. When it brings a web app, a link to start that follows.

**Big downloads come last.** Packages of 100 MB and more (such as PyTorch), what only they need, and models that run on this computer are left out at first. Stand-ins that
do nothing take their place, so the graph shows in seconds. **Install** above the graph names them with the size of the packages; the size of a model is not known before.
You can chat once they are there. What a package does while the code loads is not real until then, so a graph that is built from the answer of a local model can look different after **Install**.

**Some things are repaired without a coding agent**, free and in seconds, one after the other, up to eight:

- A package that the code imports and does not list. Only one that many people use: the name of any other could be anybody's, so that is left to you.
- What a framework says to install, such as `pydantic-ai-slim[google]`.
- Versions that cannot be installed together: those in the message may then be newer.
- Values that the code asks for and `agent.yaml` does not list. You are asked for them. A name that has a value here already is not added, as the code would get it unseen.

When a graph has several fields, or a crew several placeholders, and nothing says which one the message goes in or which one is the reply, the page asks you to choose.

These repairs are done in the copy too. You see what was done, then **See changes** and **Save**. When it does not load after that, nothing of it stays, unless a coding agent goes on from there.

When it still does not load, press **Repair with …**. The coding agent that you chose under [Ask](#ask-a-coding-agent), with its model, repairs it in its copy, and the copy is
loaded, also without the big downloads. Only this asks a model. It gets up to 3 tries, each in a new conversation that is told the problem, the files changed already and
the problems before. This goes on when you close the page. **Stop** ends it, **Watch** shows the try under way. It also ends when a problem comes back, when the coding agent
changes nothing or asks something, after 15 minutes for one try, or at the limit beside the button (0.10 US dollars unless you change it). With a subscription nobody knows
what a try costs, so there only the number of tries and the time limit it.

**It follows the project, not only the error.** The coding agent reads README and AGENTS.md first, and then what is connected: agent-dock reads from the code, without a model, which file uses which. It is told which agents the code has, which one the web app uses, what starts the project and which data is not there. It can make another agent the entry when
the one in use was only a guess, but keeps one that you chose. At the end you see **Still needed from you**, such as a key or a file and where it goes. This can take longer than repairing one line.

**Its AI stays yours to choose.** A repair keeps the provider and the model of the code, also when that key is missing. When you have the key of another provider, a list beside the button
lets you change to that one with the same repair. Should the copy ask another provider than before, the result says so before you save.

- **It works now**: nothing in the agent has changed yet. **See changes**, then **Save**, which puts them into the agent and loads it.
- Not repaired: you see the problem and why it stopped, with **Repair with …** and **Try again**. What was changed stays in the copy.

**It needs a key that you do not have.** The line above the agent names it, with two ways out: **Fill in**, or choose another model's key that is there already and press
**Change it with …**. The coding agent then changes the code, the packages and `agent.yaml` to that provider, in its copy, with the same tries and limit as a repair. Nothing changes
before you press **Save**. agent-dock does not know whether an account has money left. With Claude Code the cost is known only at the end of a try, so one try can cost more than the limit.

Loading the copy runs what the coding agent wrote, with the keys of the agent, before you have looked at it: see [Security](security.md#asking-a-coding-agent).
Without a coding agent you see the problem that is left. After a restart of agent-dock the agent is still not set up, and the changes are still in the copy.

About Git addresses:

- The address of a folder on GitHub, GitLab or Bitbucket works too. For a branch, tag or commit write its name after `#`: `https://github.com/someone/agents#v2`.
- Only `https` works. For a private repository, Git must already be signed in on the computer agent-dock runs on. For SSH, clone it yourself and choose the folder.
- The first line of `agent.yaml` says where the code came from, and which commit. For later changes of the repository, see [Newer code](tests.md#newer-code-from-a-git-address).

If the folder has an `agent.yaml`, it is used. Otherwise agent-dock looks for a graph, a crew or an agent in the code and writes
`agent.yaml` and, when it is missing or made for Poetry, `pyproject.toml`. To a `pyproject.toml` that is there it adds the packages of the framework, in a version that fits its others, and one Python to use: the one its `.python-version` names, otherwise the oldest from 3.12 that it allows, as older packages are not made for newer ones. When the packages are listed in the folder of the agent and not at the top, those are taken. A `langgraph.json` says which graph it is. When the project has an example such as
`.env.example`, the keys named there are shown, and written at the top of `agent.yaml`. Maybe not all are needed: add the ones that are under **Settings**. For a Go, Node.js or Rust project without Python it writes the `command` and `build`, and adds the helper file for JavaScript or Go. Then your
code has to use it, see [Agents in any language](any-language.md).

A project may ask for a framework that is too old for agent-dock, such as `crewai<1.0`. It then gets a newer one, and the top of `agent.yaml` says so. Code can name
files in its own folder without the path to it, as when it is started there: `from tools import search` in `app/crew.py` finds `app/tools.py`. A crew with several placeholders gets them as
fields of its message, see [JSON in and out](agent-yaml.md#json-in-and-out).

This is a guess. When the agent does not load, the page says why, and you can
[ask a coding agent to repair it](#ask-a-coding-agent) or to write a small file that wraps the code.

#### A Jupyter notebook

Bring one in as a file or by its own address, as above. Or bring in a folder: when no Python file of the folder has an agent, but a notebook (`.ipynb`) does, its code cells become `agent.py`, in order and without a model: the same notebook
always gives the same files. With several notebooks it is the first one with an agent, the shortest path first. The notebook stays in the folder.

- The packages of `!pip install` and `%pip install` lines are installed like those of `requirements.txt`.
- A cell that starts with `%%writefile name.py` becomes that file, when it is inside the folder and not there yet.
- Left out, so that loading the agent asks no model: lines that run it or only show something (`graph.invoke(…)`, a loop that asks you, `print`, pictures of the graph),
  other `!` and `%` lines, and other `%%` cells. Each leaves a comment `# Left out: …`. A cell that is not correct Python is made a comment as a whole.
- `getpass`, the secrets of Google Colab and keys written in the code read the settings of the agent instead. A key is not copied into the new files. The notebook
  itself is not changed, so a key written in it is still there: remove it before you give the folder to somebody, and better make a new key.

Only Python notebooks of up to 20 MB. The text cells are not copied into the code, and it stays one file. When the agent does not load, **Repair with …** helps as above.

### Ask a coding agent

**Ask** at the top of an agent, or on a node, lets a coding agent on your computer change it: what a node should do, a new branch, or the whole
agent. Choose one of your [coding agents](coding-agents.md), or a program that is installed. It uses your own account with that program, which
can cost money.

It opens in the place of the chat, and the chat comes back when you close it. It works on a copy. Look at the changes, then **Save** them, or go on asking. Nothing changes in the agent before that, and **Undo** takes a
saved change back. **Check that it loads** runs the copy's code on your computer, so read the changes first.
[Try the same message](tests.md#repair-a-run) shows what the agent answers with the change.
[Improve](tests.md#improve-until-the-tests-pass) under **Tests** lets it work in rounds until your tests pass.

It changes files in the copy without asking, because you look at them before you save. Beside the choice of the coding agent is how much it asks:

- **Decides itself** (the usual): it reads, searches, reads web pages and checks its work without asking. It still asks for what matters, such as
  writing outside its copy, keys and passwords, `sudo`, `git push` or sending something out. What it may do by itself is not the same for every
  program: Claude and Codex judge each action themselves; OpenCode works in a box on Linux and asks nothing; Gemini CLI asks before every command. What went by itself shows as steps in the chat.
- **Asks me**: it asks before each command and web page.
- **Plans first**: it changes nothing before you accept its plan. This is there when the program has it (Claude, OpenCode).

OpenCode is in the box when `bwrap` is installed and it starts without your own setup. Otherwise there is no wall unless the program has a sandbox of its own, so read what it asks. See [Security](security.md#asking-a-coding-agent).

It starts without the skills, plugins, connected tools and instructions that you added to the program. It then reads far fewer tokens. Your sign-in and
your model stay the same. Turn on **With my own skills, plugins and tools** when a change needs them, or when you sign in through the settings of the
program instead of its usual sign-in.
Pi is not offered, because it never asks. If you change the same file meanwhile, start over so that nothing is lost.

In the box where you type:

| | |
|---|---|
| `/` | The commands and skills of the coding agent, with a search. Your own skills are among them with **With my own skills, plugins and tools** |
| `@` | A file or a node of the agent |
| Enter, Shift+Enter | Sends, or a new line |
| ↑ in the empty box | Your last message again |
| Shift+Tab | The next of **Decides itself**, **Asks me** and **Plans first** |
| Esc | Closes the list, or stops the work, or closes **Ask** |

- **Effort** is how hard it thinks. The choices are those of the program and the model.
- What it writes and what it does show in the order they happened. A subagent is one step, with its own steps and words inside.
- A question comes with its choices. Choose one or several, or write something else.
- **+** begins a new conversation and keeps the changes. The clock beside it has the earlier ones, to go on with one. **Start over** forgets the changes too.

The first time, agent-dock starts the program to see what it offers. No model is asked for that.

To use a coding agent outside this page, see [Connect a coding agent](connect-a-coding-agent.md).

### Change the picture

On the graph you can add, change, connect and remove parts. The page writes the change into your Python code, and shows you
that code before anything is saved.

- The graph may be made at the top of a file or in a function, also in another file than the entry, such as `graph = build_graph().compile()`. A graph that is built with loops or conditions
  is left to the code: **ask a coding agent** has it written another way.
- **Add** a node, an agent, a task or a member: fill in what it is and where it belongs. A node can be
  your own function, written right there, one from a file of the agent, a model with a prompt, tools, or a question to a person. **File** can be a new one, such as `steps.py`.
- What a node can use is beside its prompt or code, as in `{draft}`: first what the nodes before it return, then the rest of the state. Drag it into the text, or press it. In a prompt, `{last_message}`
  is the newest message. Other words in braces stay as they are. On the right is what went in and out in the last run.
- **Input** and **Output** (LangGraph, a model with a prompt): all messages, the last message, one field of the state, or the prompt only; and the field that its answer goes in. They can be
  changed later as long as the function is as the page wrote it. **Structured output** asks the model for an answer with exactly these parts, and can add new fields to the state.
- Google ADK: **Output key** gives an answer a name, which the instructions of other agents can use, as in `{summary?}`. CrewAI: **Context** says which earlier tasks a task gets.
- **Connections** (under **⋯** on a node or an agent). Google ADK: which agent hands over to it, or its place in a flow. OpenAI Agents SDK: who hands over to it, and to whom it hands over. LangGraph: all that leads to it, each way out of a router too, and all that follows it. What no longer leads to it goes on to what came after it.
- **Comes after**, for a new node, can also be one way out of a router, or a new way.
- **Pull a line** from a node to an empty place: a new node after it. To another node: connects them.
- **Try** (LangGraph, on a node) changes no code: it [runs only that node](run-again.md#try-one-node-alone), with the state you fill in.
- **Pause** (LangGraph, on a node), before or after it, changes no code: runs from this page [wait there](run-again.md#stop-at-a-step).
- **Add**, then **Router**: a node that decides what comes next, by words in the text, by a model, by a person, or by your own code. Give each way out a name and say
  where it goes. A person sees the ways as buttons, and any other answer goes to **Otherwise**. A way can lead back to an earlier node; **Most rounds** ends such a loop. Its lines are labelled with the ways.
- **Retries and time** (LangGraph, on a node): how often it is tried when a connection fails, and how long one try may take. The whole node runs again, so what it sent before the error is sent twice.
  Only a function with `async def` can be given a time.
- **Check** (CrewAI, on a task): one sentence that the result must fit. A model reads it, and the task is done again when it does not, up to 3 times.
- **Add agent as a tool** (Google ADK, OpenAI Agents SDK, on an agent): it asks the new agent and goes on with the answer. With **Add agent** it hands the whole conversation over instead.
- **State** (LangGraph): the [fields that the nodes share](langgraph-agents.md#the-state), and who reads and writes each one.
- **New tool**: a function that a model can call. The first line between three quotes tells the model what it does.
- The function of a conditional edge that you wrote by hand (LangGraph) is a **router**: the small sign after its node. So is a node that only chooses, with nothing but `Command(goto=...)` in what it returns: it can still be changed and paused at. One that also saves something, or asks a person, is a box. Point at it for its name, click it for its code, where each answer goes and what it chose in the run.
- The **+** on a line puts a node or a router there, or removes the line.
- To connect two nodes, drag from the point under one node to the other. With the keyboard, open the node and choose **Connections**.
- Click a node to change its prompt, code, ways, instructions or tools, or to remove it. For a long prompt or code, **Open large** gives it a window.
- **Rename** (LangGraph, under **⋯** on a node): its name in the graph and on every line. Its function keeps its name. A router cannot be renamed here.
- **Duplicate** (LangGraph, under **⋯**, for a node with a function of its own): the same node once more, with its own function and prompt, so changing one leaves the other as it is.

After **Save** you can still press **Undo**, until you make the next change. When conversations wait for an answer in a node that you remove, the page says how many
before you save: they may not go on afterwards. A change in **Code**, by a coding agent or in your own editor can do the same. Then the page says so as soon as the agent is loaded, and **Check that it loads** under **Ask** says it before you save.

| Made with | What you can change |
|---|---|
| LangGraph | Nodes, their code, the state, lines, routers, prompts, tools, retries. Of a conditional edge that you wrote by hand, where each way goes, when the code lists them as in `{"long": "slow", "short": "end"}` |
| CrewAI | Members, tasks with their checks, and tools |
| Google ADK, OpenAI Agents SDK | Agents that a main agent hands over to, their instructions and tools. New agents as a tool, which are changed in the code afterwards |
| Pydantic AI | Instructions and tools |

This works when the code builds the graph in the plain way that the examples do. When it is built differently, for example in a loop, the page
says so and changes nothing. Files that are open in **Code** with unsaved text have to be saved first.

### Change an agent

Save with the button or Ctrl+S. The page then loads the agent and shows an error with its line. The
next message uses the new code. Work that is already running finishes with the old code.

If the file was changed in another editor meanwhile, nothing is overwritten. You choose which one to keep.

What you typed and did not save stays while you look at other parts of the page, but not after a reload.

In **Settings** you can duplicate or delete it. Deleting moves the folder
and its conversations to `trash` in the state folder. To get an agent back, move its `agent` folder
back into `agents`.

On Windows a folder can only be moved when no program uses it. If deleting is refused, close the terminal or
editor that is open in it.
