# Backup and move

One command writes all your agents, their conversations, versions, files and saved keys into one file:

```sh
uv run dock backup                 # agent-dock-20260131-0900.zip in this folder
uv run dock backup ~/safe/dock.zip # or a name of your own
```

agent-dock may keep running meanwhile.

To put it back, on this computer or another one, stop agent-dock and run:

```sh
uv run dock restore ~/safe/dock.zip
```

It says what is in the file and what it would replace, and asks first (`--yes` does not ask). Agents with the same name, and all conversations and keys that were there
before, go into `trash` in the state folder, so nothing is lost. Your other agents stay.

If you start agent-dock with `DOCK_AGENTS_DIR` or `DOCK_STATE_DIR`, set them for these commands too.

## Good to know

- **Keep `DOCK_TOKEN` as well**, in another place. The saved keys only open with the same one. With `uv run start.py` it is in the file `token` in `~/.config/agent-dock`, or
  `%APPDATA%\agent-dock` on Windows. With another token everything else works, and you set the keys again on the page.
- Treat the file like your conversations. Everything in the folders of your agents is in it, also `.env` files, which are not locked.
- Not in it: packages, which are installed again with the first message, coding agents that the page installed, their sign-ins, deleted agents, and your settings
  (the file `env` next to the token). Links in a folder are left out too.
- A project folder that a coding agent works in is not part of agent-dock. Save it yourself.
- In Docker, see [Docker](docker.md#backup).

To do it every night, let `cron` or the Windows Task Scheduler run the first command.
