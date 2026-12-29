# What an agent needs

Some agents need a program beside them, most often a database. agent-dock starts it in [Docker](https://docs.docker.com/engine/install/) and fills in the variables that lead to it.

Under **Settings**, **Needs** shows what was found in the compose file of the project, or in its packages. Nothing runs until you press **Start**. Then agent-dock

1. downloads the image, if it is not there yet
2. makes up a password, and starts it on a free port of `127.0.0.1`
3. waits until it answers
4. runs `setup`, which makes the tables

It goes on when agent-dock stops, and starts again with your computer. **Stop** keeps the data. The bin deletes it.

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

Postgres (also pgvector, PostGIS and TimescaleDB), MySQL, MariaDB, Redis, Valkey, MongoDB, Qdrant and Neo4j (with APOC) need only `image` and `gives`. Their user and database are called `app`, for Neo4j `neo4j`.

A coding agent can write this for you. It never starts Docker itself.

## Tables

`setup` runs after the database has started, and before each start of the web app. So it must do nothing when the tables are there already. It gets the variables of the agent.

## Publish

The code stays the same, and only the values change. **Publish** has two ways:

- **With** the database: a `compose.yaml` that starts the agent and its database together. The passwords are made up in a file `.env` on that server.
- **I have my own**: one line that starts the agent, with the address and the password of your database from your terminal.

In both, `setup` makes the tables when the agent starts (`DOCK_SETUP=1`). Your data does not move by itself. The [web app](web-apps.md) of the agent does not come along yet.
