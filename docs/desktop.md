# The app for Windows

Agent dock in a window of its own, with a tray icon. It brings Python, uv and git, so nothing has to be installed first.

| | |
|---|---|
| Your agents | The folder you choose at the first start; `agent-dock\agents` in your user folder is filled in. An empty one gets two examples |
| Conversations, runs and saved keys | `%LOCALAPPDATA%\agent-dock\workspaces`, for each folder of agents its own |
| Log | `%LOCALAPPDATA%\agent-dock\service.log`, or **Log** in the tray menu |
| Token | `%APPDATA%\agent-dock\token`, the same as with `uv run start.py`. The window signs in by itself |

- **Change agents folder…** in the tray menu opens another one. A folder that has agents is opened as it is. Into an empty one you can move yours, with their conversations and
  keys, or begin with the examples. What is running stops.
- A folder with other things in it gets a folder `agent-dock` for the agents. One on the network or in WSL cannot be chosen, and OneDrive would sync all installed packages.
- Closing the window leaves agent-dock running, so shared agents and timers go on. **Quit** in the tray menu stops it, and everything it started.
- **Start with Windows** is in the tray menu too, and off at first.
- It uses port 8790, or the next free ten (8800, 8810) when something answers there, and the same one next time.
- The installer is not signed, so Windows says that it does not know the publisher: **More info**, then **Run anyway**.
- Uninstalling leaves your agents and conversations.
- There are no updates by themselves. Install a newer version over the old one.
- Coding agents such as Claude Code are not part of it. Install and sign in to them on the page or in a terminal.

## Building it

`desktop/build.sh`, on Linux with uv, Node.js and Docker. Versions and checksums of what it downloads are at its top. `desktop/build.sh unpacked` leaves out the installer.
The service is started by `desktop/service.mjs` with `dock serve --until-input-ends`, so it also ends when the app crashes.
