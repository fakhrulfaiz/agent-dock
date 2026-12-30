# Code that stays in its folder

A person who works on an agent in an editor wants one copy of it. The guide for people is [Bring your own code](../admin-page.md#code-you-already-have).

- The agent has its folder among the agents as always, with `agent.yaml`, the tests, and `.dock-code`: the path of the folder with the code. `Agent.directory` is the first,
  `Agent.code` the second. For all other agents they are the same.
- `dock.files` finds each file: `agent.yaml`, `tests.yaml` and `test-files` are ours, everything else is theirs. So the page, versions, Ask and the edits on the picture
  need to know nothing. What starts a program or walks through the folder uses `Agent.code`.
- `.dock-code` begins with a dot, and `dock.files` refuses such names. So no coding agent, app or downloaded agent can point agent-dock at a folder. It is not a setting in `agent.yaml` for that reason.
- **Packages.** Our folder gets a project that names theirs as a source with `package = false`. uv then installs what theirs lists, and writes nothing into it. A `requirements.txt`
  or a list of Poetry is translated. It is made again before each start, so a package they add counts.
- **Copies** for Ask, tests and tries have all files in one folder. Their packages are installed from a folder beside the copy that points to it in the same way.
- **Not with a fence or a sandbox.** Those are for code nobody knows, which should not work on the folder of a person. Such an agent has to be copied first, and so has one for an image.
- Deleting moves only our folder to the trash.
- **Git** is left alone: agent-dock keeps versions of its own and never commits. What it saves shows as a change in the person's repository.
