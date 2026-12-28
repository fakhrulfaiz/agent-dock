# An agent from a notebook

Approved 2026-12-29. Many agents on GitHub are Jupyter notebooks. Bringing one in should give a normal agent, without a model: the same notebook always gives the same files.

## What happens

`bring` (a folder and a Git address use the same way) first looks as today. Only when no `.py` file has an agent that is recognised, and there is an `.ipynb`, it is turned into `agent.py`
(another free name when that exists). When there are several notebooks, each is tried and the first with a recognised agent is taken, the shortest path first. The notebook stays in the folder.

| In the notebook | Becomes |
|---|---|
| Code cells | One Python file, in order, with a comment `# Cell 3` before each |
| `!pip install x`, `%pip install x`, `!uv pip install x` (also `-q`, `-U`, quotes, several, continued lines) | Packages, as from `requirements.txt`. Not `-r`, files, addresses |
| `%%writefile name.py` at the start of a cell | That file, when the path stays inside the folder and does not exist |
| Other `!` and `%` lines, `%%` cells of another kind (`%%bash`, `%%html`), pictures (`display(Image(...))`, `draw_mermaid_png`) | Left out |
| A statement at the top that only runs the agent or shows something: a bare call or a `for` or an assignment whose call is `.invoke/.stream/.ainvoke/.astream/.kickoff/.run/.run_sync/.run_async`…, `print(...)`, a bare name, `await` at the top | Left out: importing the agent must call no model |
| `google.colab` imports, `userdata.get("X")`, `getpass(...)`, `os.environ["X"] = getpass(...)`, `os.environ["X"] = userdata.get("X")` | Reads `os.environ` instead, and X is one of the variables the agent needs. An assignment of a key written as text into `os.environ` is left out and the key is never copied anywhere |
| Text cells, outputs | Not copied |

A statement that is left out leaves one comment line `# Left out: agent.invoke(...)` (first line, at most 100 characters, and never when it holds a key), so that a person and the coding agent see it.
Names that later code needs from a left-out assignment: keep the assignment out, loading then says what is missing and Set up repairs it.
When a cell cannot be parsed, only that cell is commented out whole.
A notebook in another language than Python is not converted. A notebook over 20 MB is refused with a plain sentence.
The version of the agent that is defined last is taken when there are several, as `entry_in` does.

The page of a Git address (`Look at it`) shows the resulting files like others, and folders that hold only a notebook are offered too (`SIGNS` in `repositories.py`).

**Not done:** splitting into several files. Cells share variables, so that can break an agent that works; a person can ask the coding agent for it.
