# Settings

agent-dock is set up with environment variables. Only `DOCK_TOKEN` is required, and only for
`dock serve`.

| Variable | Default | Meaning |
|---|---|---|
| `DOCK_TOKEN` | none | The password for the page and your apps. At least 32 characters |
| `DOCK_HOST` | `127.0.0.1` | The network address to listen on. The default accepts this computer only |
| `DOCK_PORT` | `8790` | The port. Without it, `PORT` counts, which some hosts set |
| `DOCK_AGENTS_DIR` | `./agents` | The folder with your agents |
| `DOCK_STATE_DIR` | `./state` | Where conversations are saved |
| `DOCK_PACKAGES_DIR` | in each agent's folder | Where the packages of agents go. For a [container](docker.md), which cannot use those of another system |
| `DOCK_EDIT` | off | `1` lets the page make, change and delete agents. Read [Security](security.md#editing-on-the-page) first |
| `DOCK_WEB_PORT` | one above `DOCK_PORT` | The port for the [web apps of agents](web-apps.md). It opens when the first one starts |
| `DOCK_WEB_URL` | none | Where people reach that port through a web server with HTTPS, such as `https://apps.example.com` |
| `DOCK_IDLE_MINUTES` | `15` | How long an unused agent keeps its process before it is closed. The next message starts it again |
| `DOCK_CREW_PROCESSES` | `4` | How many messages one CrewAI agent, Python function or program works on at once. More messages wait. Each takes memory. `at_once` in its [limits](limits.md) comes first |
| `DOCK_RUN_MINUTES` | no limit | How long an agent without a [limit](limits.md) of its own may work on one message |
| `DOCK_DAY_TOKENS` | no limit | How many tokens an agent without a limit of its own may use in one day |
| `DOCK_MONTH_MONEY` | no limit | How many US dollars an agent without a limit of its own may use in one month |
| `DOCK_PRICES` | none | What models cost, such as `deepseek-flash=0.3/0.5/0.03`. See [Prices](limits.md#prices) |
| `DOCK_RECORD_DAYS` | `14` | How many days [what goes in and out of steps](agent-yaml.md#what-goes-in-and-out-of-steps) is kept, for agents that keep it. `0` keeps it as long as the run |
| `DOCK_KEEP_DAYS` | `0` | Conversations not used for this many days are [deleted](#old-conversations-and-the-trash). `0` keeps them |
| `DOCK_TRASH_DAYS` | `0` | What has been in the trash for this many days is [deleted](#old-conversations-and-the-trash). `0` keeps it |
| `DOCK_FILE_MB` | `10` | The largest [file](files.md#limits) of a message, in MB. All files of a message together can have twice that |
| `DOCK_TRACES_URL`, `DOCK_TRACES_HEADERS`, `DOCK_TRACES_TEXT` | none | Where [traces](traces.md) go, for another tool |
| `DOCK_PROGRAMS_DIR` | in the state folder | Where coding agents go that agent-dock installs |
| `DOCK_DEEPSEEK_URL`, `DOCK_OPENAI_URL`, `DOCK_GEMINI_URL` | the provider's own | Where a [connection](keys.md#keep-a-key-away-from-the-agent) sends requests, and where **Check** asks about a key |
| `DOCK_BWRAP` | `bwrap` on the `PATH` | The bubblewrap that makes [fences](fence.md) |
| `DOCK_SANDBOX_URL` | `http://127.0.0.1:3090` | Where Agentry Sandbox is, for agents that [run in a sandbox](sandbox.md) |
| `DOCK_SANDBOX_OWNER` | none | Whose sandboxes they are, when that service is shared with Agentry and asks for an owner |
| `DOCK_DOCS` | none | [More documentation](connect-a-coding-agent.md#documentation) to search: `name=https://…/llms.txt`, with commas between several |
| `DOCK_CONTEXT7` | off | `1` allows looking things up with Context7, which receives the question. `CONTEXT7_API_KEY` is optional |
| `DOCK_TELL_HOSTS` | none | Hosts that agent-dock may [call when a message is done](use-from-your-app.md#be-told-when-it-is-done), such as `shop.example.com`, with commas between several |
| `DOCK_ANSWER_MINUTES` | `30` | How long a [coding agent](coding-agents.md#permission), or a [tool that asks first](mcp-servers.md#when-it-asks), waits for your answer. After that, what it asked for does not happen |

`./agents` and `./state` are in the folder you start agent-dock from.

To keep your agents outside the agent-dock folder:

```sh
export DOCK_AGENTS_DIR=~/my-agents
uv run dock serve
```

```powershell
$env:DOCK_AGENTS_DIR = "$HOME\my-agents"
uv run dock serve
```

In PowerShell a variable holds until you close the window. `Remove-Item Env:DOCK_AGENTS_DIR` removes it.

## Old conversations and the trash

Nothing is deleted unless you set one of these two. agent-dock looks when it starts and then every 6 hours.
What is deleted cannot be brought back, except from a [backup](backup.md).

With `DOCK_KEEP_DAYS`, a conversation goes when its last message is older than that: its messages and
replies, its runs and their [files](files.md), and what the agent's framework saved about it. A message
id from it is no longer known, so sending it again runs it again. A conversation stays while a message in
it is being worked on or a question waits for your answer, and also when agent-dock cannot tell when it
was last used. What an agent in a [sandbox](sandbox.md) keeps inside the sandbox stays there, and so does
what an agent's own code saves elsewhere.

With `DOCK_TRASH_DAYS`, entries of `state/trash` and the copies in `state/before-update` go when the date
in their name is older than that. Other files in these folders stay.

## Keys for your agents

Keys such as `DEEPSEEK_API_KEY` can be set [on the page](keys.md), or in the same way as these settings, before you start the service. An agent sees
one only if its [`agent.yaml`](agent-yaml.md#environment-variables) lists it. `.env` files are not
read. To load one yourself:

```sh
set -a; source .env; set +a
uv run dock serve
```

```powershell
Get-Content .env | ForEach-Object {
  if ($_ -match '^\s*([A-Za-z_]\w*)=(.*)$') { Set-Item "Env:$($Matches[1])" $Matches[2].Trim('"') }
}
uv run dock serve
```

Settings are read at the start, so restart the service after a change.

## Sending a message from a script

`dock send <agent> "<message>"` sends a message to the service that runs and prints the reply. It uses `DOCK_TOKEN`, and `DOCK_URL` when the service is not at
the usual address. A timer can [use it](docker.md#a-report-every-morning).
`--file report.csv` sends a file with it, and can be used several times. For a [file in the reply](files.md) it prints the address, which opens with `DOCK_TOKEN`.

## Starting it from another program

`dock serve --until-input-ends` stops when its standard input is closed. The program keeps a pipe to it open
and closes the pipe to stop it. The service then finishes in order. If the program crashes, the pipe closes
too. On Windows this is the only way to stop it in order without a terminal, as there are no signals.

## For Agentry

These two go in the environment of Agentry's API, not of agent-dock. See
[Connect to Agentry](connect-to-agentry.md).

| Variable | Meaning |
|---|---|
| `AGENT_DOCK_URL` | The address of agent-dock, such as `http://127.0.0.1:8790` |
| `AGENT_DOCK_TOKEN` | The value of `DOCK_TOKEN` |
