# Files and images

How files go to an agent and back. The guide for people is [Files and pictures](../files.md); what is left is in [the backlog](../backlog.md).

**Not goals:** voice and video, a file manager, files of any size, reading PDF or Word files for an agent that cannot do so itself.

## The way in

- A file is a `raw` part of the A2A message, with `filename` and `mediaType`. Plain JSON and AG-UI make such parts. A part with a `url` is refused: the service would load an
  address somebody else chose.
- `DockHandler` takes the content out of the message before the A2A library saves the task, so the database of tasks holds only names.
- `attachments.py` checks number, size and type. The first bytes say what is a picture or a PDF, not the sender. The name is only shown, never used as a path.
- They are kept in `<agent>.files/<run>/` of the state folder, under names of our own, and go to the trash with the agent. They are removed together with the details of the run.
- The process gets `files` with each message, see [the contract](contract.md). Both that and the event `file` are additions, so the version stays 1.

## What an agent takes

`Kind.files` is `path` for kinds whose code opens files itself (functions, programs, coding agents), and `message` for those where a model reads the message.

- `path`: every file, or only what `accepts` names.
- `message`: text files always, put into the message, and what `accepts` names. We cannot tell which models can see, and some refuse the whole request, so pictures are off until
  somebody turns them on. `Kind.sees` says what the page offers there.
- An agent that `takes` an object gets no text of ours in its fields, so there only `accepts` counts.

The agent card has the same as `defaultInputModes`, and `GET /agents` as `files`.

## PDF and pictures for CrewAI

CrewAI passes a message on as it is, and each provider writes a PDF in its own way. `for_provider` in `dock_tools.py` knows those of OpenAI, Anthropic, Gemini and Bedrock.
All others get the way of OpenAI.

## In tests and tries

- A test names its files by their path in the agent's folder. Those of a run are copied to `test-files/`, which is no part of the agent's code: no new version, no restart.
- What the agent gives is kept in memory with the latest try, at most 50 MB together, and gone with the next one.
- Files between agents work as in the service (`files_of` in `team.py`).

## Pictures in saved conversations

LangGraph saves the whole state after each step. A picture in it would be saved again and again. So the message holds `[picture <id>]`, as it does for pictures of tools, and
the hook that runs before each request to a model puts the picture in. It reads it from the folder, so this works after a restart. Once the run is removed, the mark stays and the
model gets no picture.

CrewAI writes its messages into a database of its own after a request, so there the pictures are taken out again.

## The way back

- The event `file` has a path. The service reads the file at once, so that the agent can delete it. With an `id` the agent waits for the answer, and can handle a refusal.
- Everything that runs an agent has to answer that event: the service, `dock run`, and a try.
- A coding agent gets the tool `give_file` from the small MCP server it starts anyway for tools of `agent.yaml` (`_dock_mcp_bridge.py`). The call ends in the same event, so the same
  rules decide what may be given. Nobody is asked about it. Pi does not use MCP servers, so it has none (`Program.mcp`).
- The file must be in the agent's folder, the folder of a coding agent, or the temporary folder. Folders are opened one from the other without following links, as for the code
  on the page, and names of secrets are refused.
- Each is an A2A artifact of its own with a `url` part. Clients that show only the latest artifact would lose the reply, so the whole reply is sent once more after them. The plugin
  for Agentry puts pictures into the store of the harness (`attachments`) and links the others. It asks for a file at the address of its own settings and takes only the path of
  `url`, so the token goes nowhere else. The harness turns other files of the person into text before a plugin sees them.
- The address is `/agents/<id>/attachments/<run>/<file>`, with `/ask` or `/trial` after the id for those of the coding agent and of a try. An app cannot open those two. It must not be below `/files/`, which is the code of the agent: a token of an app opens the first and never the second.

## Safety

- A download needs the token, and is sent as an attachment with `nosniff` and a content policy that allows nothing. An app gets only those of its own conversations.
- The page draws only PNG, JPEG, GIF and WebP by their first bytes, from `blob:` addresses. SVG and HTML are only saved, as they can hold scripts.
- The log has no names of files.

## In a sandbox

Files are copied to `files/<run>/` there, and those the agent gives are read by our helper `_dock_there.py` with the same rules.
