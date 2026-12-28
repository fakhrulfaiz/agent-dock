# What an agent needs

For people who use it: [needs.md](../needs.md). Code: `needs.py`; `setup` runs in `serving.py`.

## Approaches

| Way | Why or why not |
|---|---|
| **Our own short list, started with `docker run`** | Picked. It can say only what is safe, needs no change of the project, and the same list makes the compose file for a server |
| `docker compose up` with the file of the project | Refused. Such a file can ask for any folder and any right, and it also starts the program itself |
| A database made with a package, without Docker | Only for some, and another one than on the server |

## Rules

- There is no field for a folder of this computer, for rights or for the network. A field that is not known is refused, so nothing is ignored in silence.
- Whoever controls Docker controls the computer. So only a person starts it: the routes need editing and the page's own origin, and coding agents are told never to run it.
- The values are not written over what a person typed. `Agent.value_of` asks `needs.book` first while it is on; after **Stop** the typed ones count again.
- The password is made once for each volume, since a database takes it only when its data is made. It stays in the encrypted keys when the agent is deleted, as the volume does.
- Containers are made anew at each start, so a change in `agent.yaml` counts. The data is in the volume.
- `pg_isready` asks over TCP: during its first start Postgres runs once for itself, on a socket only.
- The name of a container has a mark of the state folder in it, so two agent-docks do not take each other's.
