# On a server with Docker

This runs agent-dock on a server, so that your agents are there when your own computer is off. You need Linux with
[Docker](https://docs.docker.com/engine/install/) and its Compose plugin. The server can have an Intel, AMD or ARM processor.

To put chosen agents into one image instead, for a service that runs containers, see [Agents in an image](pack-agents.md).

## Start

```sh
git clone https://github.com/fakhrulfaiz/agent-dock.git
cd agent-dock
echo "DOCK_TOKEN=$(openssl rand -hex 32)" > .env && chmod 600 .env
docker compose up -d
```

The first time it builds the image, which takes some minutes. Without a token it does not start.

`docker compose logs -f` shows what it does. `docker compose down` stops it and keeps everything.

It starts again by itself after a crash, and when the server starts.

## Open the page

agent-dock can be reached only from the server itself. From your own computer, open a tunnel:

```sh
ssh -L 8790:127.0.0.1:8790 you@your-server
```

Leave it open, go to <http://127.0.0.1:8790>, and sign in with the token from `.env`.

To reach it without a tunnel, or from other apps, put a [web server with HTTPS](security.md#on-a-server) in front. Do not open the port itself:
the token could be read on the way.

## Your agents

Each agent is a folder in `agents`. To keep them elsewhere, add `DOCK_AGENTS=/home/me/my-agents` to `.env`. Agents run as user 1000. Give the folder
to that user when it is not yours already, as agents may write into their own folder: `sudo chown -R 1000:1000 agents`.

A changed file counts from the next message on. No restart is needed.

Keys go into `.env`, one on each line, such as `DEEPSEEK_API_KEY=...`. An agent gets only those its [`agent.yaml`](agent-yaml.md) lists. After a change in
`.env`, run `docker compose up -d` again.

## Settings

These have another value than usual. Change them in `.env`.

| Variable | Here | Meaning |
|---|---|---|
| `DOCK_RUN_MINUTES` | `15` | How long an agent without a [limit](limits.md) of its own may work on one message. `0`: no limit |
| `DOCK_DAY_TOKENS` | `1000000` | How many tokens an agent without a limit of its own may use in one day |
| `DOCK_MONTH_MONEY` | no limit | How many US dollars such an agent may use in one month. This needs `DOCK_PRICES`, or prices set on the page |
| `DOCK_PRICES` | none | What models cost. See [Prices](limits.md#prices) |
| `TZ` | `UTC` | Your time zone, such as `Asia/Kuala_Lumpur`. It says when a day begins |
| `DOCK_PORT` | `8790` | The port on the server |
| `DOCK_EDIT` | off | `1` lets the page make and change agents. Everyone with the token can then [run code there](security.md#editing-on-the-page) |

The [other settings](settings.md) work too. The addresses and folders inside the container stay as they are.

## A report every morning

agent-dock has no timer of its own. The one of the computer can send a message:

```sh
docker compose exec -T dock dock send daily-report "Write the report for today"
```

It waits for the reply and prints it. The run is also on the page, under **Runs**. The command ends with 0 when all went well, 1 when it failed, and 2 when
the agent asks something: answer that on the page.

**Linux.** `crontab -e`, then one line. This is for 7:00 from Monday to Friday:

```
0 7 * * 1-5 cd /home/me/agent-dock && docker compose exec -T dock dock send daily-report "Write the report for today" >> report.log 2>&1
```

**Windows**, with agent-dock [started without Docker](getting-started.md). In PowerShell:

```powershell
$do = New-ScheduledTaskAction -Execute "uv" -Argument 'run dock send daily-report "Write the report for today"' -WorkingDirectory "C:\agent-dock"
$when = New-ScheduledTaskTrigger -Daily -At 7am
Register-ScheduledTask -TaskName "Daily report" -Action $do -Trigger $when
```

There, `dock send` needs the token: set `DOCK_TOKEN` as a variable of your user in the Windows settings. Without Docker, Linux works the same way.

Each message starts a new conversation. With `--conversation daily` the agent goes on with the same one and knows what it wrote before. That costs more tokens
each day, as a model reads the whole conversation again.

Give an agent that runs alone a [connection and limits](limits.md).

## With a database

**Publish** gives a compose file that starts the agent and what it [needs](needs.md#publish) together, or the line for a database you have already.

## Use it from your app

Make a [token for the app](use-from-your-app.md#a-token-for-your-app) on the server:

```sh
docker compose exec dock dock app add "Shop page" approve-expense
```

An app in another container of the same Compose file reaches agent-dock at `http://dock:8790`. From elsewhere it needs the web server with HTTPS.

## Update

```sh
git pull
docker compose up -d --build
```

Agents, conversations and keys stay. Runs that are going on are stopped and marked **Failed**, and do not start again by themselves. When an update
changes how conversations are saved, it first puts a copy into `state/before-update`.

## Backup

Three things belong together: the `agents` folder, `.env`, and what agent-dock saves itself. For the last one:

```sh
docker compose stop
docker compose run --rm -T --no-deps --entrypoint tar dock -C /data -cz --exclude=./uv --exclude=./packages . > dock-data.tgz
docker compose start
```

`dock-data.tgz` has conversations and saved keys. The keys can only be read with the token in `.env`, so keep `.env` in another place.

To put it back, on this server or a new one, before the first start there:

```sh
docker compose run --rm -T --no-deps --entrypoint tar dock -C /data -xz < dock-data.tgz
docker compose up -d
```

## What is different in the container

- Node is not in it, as most agents do not need it. For [coding agents](coding-agents.md), [Ask](admin-page.md) and agents in JavaScript, add `DOCK_WITH=node` to `.env` and run
  `docker compose up -d --build`. The page can then install a coding agent. Give it an API key in `.env`, as there is no browser to sign in with.
- Agents in [other languages](any-language.md) need their own tools: make an image that starts with `FROM agent-dock` and adds them.
- [Sandboxes](sandbox.md) do not work from it yet.
- The packages of agents are in the volume, not in the agents folder.
- Agents are kept away from the rest of the server, but not from each other. The container has no limit for memory: add `mem_limit: 4g` to `compose.yaml` if other
  things run on the server.
- Start only one. A second one with the same volume refuses to start.
