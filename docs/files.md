# Files and pictures

People can send files to an agent, and an agent can give files back.

On the page, press the paper clip beside the message, drop files on the chat, or paste a screenshot. Pictures an agent gives are shown in the chat. Every other file has a
button that saves it. **Ask** has the same paper clip: send the coding agent a screenshot of what is wrong, or a file the agent should be able to read.

Try it with [`agents/chart-maker`](../agents/chart-maker). It needs no key: it reads a CSV file with a name and a number in each line, and gives back a picture.

```sh
printf 'Tea,120\nCoffee,340\n' > sales.csv
uv run dock run chart-maker "Drinks sold" --file sales.csv
```

The picture is then `chart.png` in the folder you are in.

## What an agent takes

| Kind | Text files, such as code and CSV | Pictures and PDF | Other files |
|---|---|---|---|
| Python function, JavaScript, Go and other programs | yes | yes | yes |
| Coding agents | yes | yes. They see pictures when the program can, and can open the file otherwise | yes, as a file they can open |
| LangGraph, CrewAI, Google ADK, Pydantic AI, OpenAI Agents SDK | yes, as part of the message | when you turn them on | no |
| An agent that [`takes`](agent-yaml.md#json-in-and-out) an object | only what `accepts` names | only what `accepts` names | only what `accepts` names |

Pictures and PDF files need a model that can see them, and agent-dock cannot tell which can. So turn them on yourself, in **Settings** under **Files**, or in `agent.yaml`:

```yaml
accepts: [image/*, application/pdf]
```

For a function, a program or a coding agent `accepts` works the other way: without it they take every file, and with it only the types it names. A file that an agent does not
take is refused before the agent starts, with a sentence that says what it takes.

## Use them in code

| Kind | The files of a message | Give one back |
|---|---|---|
| Python function | `context.files` | `context.file("chart.png")` |
| JavaScript | `run.files` | `await run.file("chart.png")` |
| Go | `run.Files` | `run.File("chart.png")` |
| LangGraph, CrewAI, Google ADK, Pydantic AI, OpenAI Agents SDK | `files()` from `dock_tools`. The model has them already | `give_file("chart.png")` from `dock_tools` |
| Coding agents | They get the path of each | They have a tool for it, so just ask: "give me the report as a file". Not Pi. Files they change are under **Work** |
| Other languages | [`files` in a message](any-language.md#the-messages) | [A `file` message](any-language.md#the-messages) |

Each file has a `name`, a `type` such as `text/csv`, its `size` in bytes, and a `path` for reading it:

```python
import csv

def run(message, context):
    context.step("Read the file")
    with open(context.files[0]["path"], encoding="utf-8") as f:
        rows = list(csv.reader(f))
    draw(rows).save("chart.png")
    context.file("chart.png")
    return f"Here is the chart of {len(rows)} lines."
```

In a node or a tool of a framework:

```python
from dock_tools import files, give_file

async def report(state: State):
    write_report(state["rows"], "report.pdf")
    await give_file("report.pdf", "Report for March.pdf")
```

- The second value is the name people see. Without it, it is the name of the file.
- In code that is not `async`, use `give_file_and_wait`.
- The file must be in the agent's own folder or in the temporary folder. It is copied at once, so you can delete it then. Better write to the temporary folder: an agent
  can work on several messages at the same time.
- Do not change the files under `path`.
- With a LangGraph graph that calls its model without LangChain, the model gets text files, but no pictures.

### Files that your code only saves

Code from elsewhere often just writes a file, such as `open("out/report.md", "w")`. agent-dock compares the agent's folder before and after each message and keeps a copy of what is new
or changed with that run: in the chat on the page of agent-dock and under **Runs**, as **Files it wrote, only for you**, to read or download. The next message may write over the file
itself, but not over the copy.

- Only you see them. Apps and shared chats do not get them, as nobody decided to give them away. Use `give_file` for a file that everyone who asks should get.
- Up to 20 for each run, and none larger than a file may be. Logs, databases, keys and hidden files are left out, and so are files outside the agent's folder, such as in `/tmp`.
- When an agent works on two messages at the same time, a file can show with both.
- Not for coding agents, which show their changes under **Work**, not for an agent in a sandbox, and not with `record: false`.

An agent can pass files on to [another agent](other-agents.md): `ask_agent("reader", "What is in it?", files=["bill.pdf"])`. These are names of files that came with the message or that
it gave. What the other agent gives goes to the person too.

Files also work in [tests](tests.md#tests) and when you try a change.

## Limits

- 10 files with a message, and 10 with a reply.
- 10 MB for a file, and twice that for all files of a message. [`DOCK_FILE_MB`](settings.md) changes the first number, and the second with it.
- 200 KB for text files that become part of a message.
- A model gets the latest 8 pictures of a conversation with each request.
- Files stay on the computer of agent-dock as long as the run they belong to, which is for the last 200 runs of an agent. After that a model no longer sees them either.
- An answer to a question of an agent cannot have files. Send them with the message after it.

From your own app, see [Files](use-from-your-app.md#files) for plain JSON and A2A, and [Files](web-page.md#files) for AG-UI.
