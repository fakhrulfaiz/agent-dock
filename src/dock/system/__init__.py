"""What differs between Linux and Windows. The rest of the code asks here and is the same on both.

`posix.py` and `windows.py` offer the same names:

- `start`: starts a program without a window and returns it with its `Group`, which ends it and all it started
- `Folder`: a folder inside an agent, reached without following links
- `move`: moves a file or folder, whole or not at all
- `retry`: does a file operation again when another program is in the way for a moment
- `InUse`: the error when it stays in the way
- `good_name`: whether a file or folder can have this name here
- `left_out`: whether listing and copying an agent goes without this file or folder. On Windows a junction leads out of
  the agent, and Python walks into it as into a real folder
- `with_folder`: a command for a terminal that runs with a variable set to a folder, which it makes first
- `browser`, `HANDS_OVER_LINKS`: variables that make a program hand over the address it wants to open, and whether they do
- `roots`: where all folders start; on Windows each drive
- `fence_missing`: why no fence can be made here, and `fence_command`: the beginning of a command behind one (dock.fence)
- `tied`: a command that ends when agent-dock does, and `listens_widely`: whether a port is open to other computers
- `ENVIRONMENT`, `EXTRA`: the variables of the user, and values of ours, that every agent gets
- `VENV_PYTHON`: where Python is in a virtual environment
- `LOCKS_FILES`: whether files that are in use cannot be replaced or moved
"""

import sys

if sys.platform == "win32":
    from dock.system.windows import (
        ENVIRONMENT, EXTRA, HANDS_OVER_LINKS, LOCKS_FILES, VENV_PYTHON, Folder, Group, InUse, browser, fence_command, fence_missing, good_name, left_out, listens_widely, move, retry, roots, start,
        tied, with_folder,
    )
else:
    from dock.system.posix import (
        ENVIRONMENT, EXTRA, HANDS_OVER_LINKS, LOCKS_FILES, VENV_PYTHON, Folder, Group, InUse, browser, fence_command, fence_missing, good_name, left_out, listens_widely, move, retry, roots, start,
        tied, with_folder,
    )

__all__ = [
    "ENVIRONMENT", "EXTRA", "HANDS_OVER_LINKS", "LOCKS_FILES", "VENV_PYTHON", "Folder", "Group", "InUse", "browser", "fence_command", "fence_missing",
    "good_name", "left_out", "listens_widely", "move", "retry", "roots", "start", "tied", "with_folder",
]
