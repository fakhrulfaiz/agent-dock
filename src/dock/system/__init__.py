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
- `ENVIRONMENT`, `EXTRA`: the variables of the user, and values of ours, that every agent gets
- `VENV_PYTHON`: where Python is in a virtual environment
- `LOCKS_FILES`: whether files that are in use cannot be replaced or moved
"""

import sys

if sys.platform == "win32":
    from dock.system.windows import (
        ENVIRONMENT, EXTRA, LOCKS_FILES, VENV_PYTHON, Folder, Group, InUse, good_name, left_out, move, retry, start,
    )
else:
    from dock.system.posix import (
        ENVIRONMENT, EXTRA, LOCKS_FILES, VENV_PYTHON, Folder, Group, InUse, good_name, left_out, move, retry, start,
    )

__all__ = [
    "ENVIRONMENT", "EXTRA", "LOCKS_FILES", "VENV_PYTHON", "Folder", "Group", "InUse", "good_name", "left_out", "move",
    "retry", "start",
]
