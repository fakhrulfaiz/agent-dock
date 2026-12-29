# What an agent needs

Some agents need a program beside them, most often a database. agent-dock starts it in [Docker](https://docs.docker.com/engine/install/) and fills in the variables that lead to it.

Under **Settings**, **Needs** shows what was found in the compose file of the project, or in its packages. Nothing runs until you press **Start**. Then agent-dock

1. downloads the image, if it is not there yet
2. makes up a password, and starts it on a free port of `127.0.0.1`
3. waits until it answers
4. runs `setup`, which makes the tables

**Stop** keeps the data. The bin deletes it.

## Asleep

A database takes memory also when nobody asks it anything. So it stops when its agent was not used for 15 minutes (`DOCK_IDLE_MINUTES`), and starts again before the next message, which then takes some seconds longer. **Wake** starts it now, to look into it.

It stays awake while the agent has a process, while its web app runs, while data is loaded, and while its own page is open. A program outside of agent-dock that uses it is not seen. For that, write `sleep: false`.

Starting the web app of the agent starts this too, unless you filled in the variables yourself: then your own database is used.

## In agent.yaml

```yaml
needs:
  db:
    image: pgvector/pgvector:pg17
    gives:
      DATABASE_URL: postgresql://app:{secret}@{host}:{port}/app
setup: python manage.py migrate --noinput
```

| Name | What it is |
|---|---|
| `image` | The image, with its version |
| `gives` | The variables that the agent gets. `{host}`, `{port}` and `{secret}` are filled in |
| `port` | The port inside its container |
| `data` | The folder inside its container that is kept |
| `environment` | Variables for the container itself |
| `command` | What follows the image, when it needs that |
| `ready` | A command in the container that succeeds once it answers. Without one, its port has to be open |
| `sleep` | `false` when it must never stop by itself |
| `page` | Where its own page is, such as `9001` or `8080/ui`. Needed only when the image does not name that port |

Postgres (also pgvector, PostGIS and TimescaleDB), MySQL, MariaDB, Redis, Valkey, MongoDB, Qdrant and Neo4j (with APOC) need only `image` and `gives`. Their user and database are called `app`, for Neo4j `neo4j`.

A coding agent can write this for you. It never starts Docker itself.

## Its own page

Many of these have a page, such as Neo4j and Qdrant. agent-dock opens every port that the image names on `127.0.0.1` and looks which one answers with a page. **Page of …**, under Needs and under
[Data](data.md), opens it, and shows the user and password that were made up.

The page comes through agent-dock, on the port of [web apps](web-apps.md), so it also opens on your phone. Only the browser where you pressed the button gets in.

One that started before this was there has to be stopped and started once.

## Tables

`setup` runs after the database has started, and before each start of the web app. So it must do nothing when the tables are there already. It gets the variables of the agent.

## Publish

The code stays the same, and only the values change. **Publish** has two ways:

- **With** the database: a `compose.yaml` that starts the agent and its database together. The passwords are made up in a file `.env` on that server.
- **I have my own**: one line that starts the agent, with the address and the password of your database from your terminal.

In both, `setup` makes the tables when the agent starts (`DOCK_SETUP=1`). Your data does not move by itself. The [web app](web-apps.md) of the agent does not come along yet.
