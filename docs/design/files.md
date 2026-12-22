# Files and images

A plan, not built yet. It is part 4 of [the backlog](../backlog.md).

**Goal.** A person sends a picture or a file to an agent and gets files back, on the page and over A2A.

**Not goals:** voice and video, a file manager, files of any size, reading PDF or Word files for an agent that cannot do so itself.

## What a person sees

- A paper clip next to the message box. Dropping a file on the chat and pasting a screenshot work too.
- Small pictures of what will be sent, each with a cross to take it away.
- Pictures from the agent are shown in the chat. Any other file has its name, size and a **Download** button.
- When an agent cannot take a file, the page says so before it is sent.

## What each kind can take

| Kind | Text files, code, CSV | Images and PDF | Files back |
|---|---|---|---|
| Coding agents | yes, as a path it can read | images when the program says it takes them, else as a path | pictures in its reply; changed files are under **Work** already |
| Python, JavaScript, Go | yes, as a path | yes, as a path | `context.file(path)` |
| LangGraph, Google ADK, Pydantic AI | yes, put into the message | when turned on, as content of the message | a function in `dock_tools` |
| CrewAI | yes, put into the message | later | the same function |

Text files work with every model, as they become part of the message. Images need a model that can see. agent-dock cannot tell which
can, so images are off for agents with a model until `agent.yaml` has them:

```yaml
accepts: [image/*, application/pdf]
```

Settings has a checkbox for each.

## How it works

- **In.** A file is a `raw` part of the A2A message, with `filename` and `media_type`. A part with a `url` is refused: the service would
  load an address somebody else chose.
- **Kept** in `<agent>.files/` of the state folder, so it goes to the trash with the agent. Files are removed together with the details
  of their run, which are kept for the last 200. The name a file came with is only shown, never used as a path.
- **Contract.** Each of `messages` gets `files`: a list of `name`, `type`, `size` and `path`. A new event `file` has `path` and `name`; the
  service copies the file at once. Both are additions, so the version stays 1 and older programs go on working.
- **Out.** An own artifact for each file. The artifact `reply` stays as it is, as the plugin for Agentry reads the text of all artifacts.
- **Limits.** 10 MB a file, 10 files and 20 MB a message; 200 KB for a text file put into a message. A setting changes the first ones.
- **Agent card.** Its input types come from `accepts`, so other apps know too.

## Safety

- Pictures are drawn only when they are PNG, JPEG, GIF or WebP by their first bytes. SVG and HTML are only downloaded, as they can hold scripts.
- A download needs the token, and is sent as an attachment with `nosniff`. The page gets `blob:` for pictures in its content policy, nothing else.
- What an agent sends back must be a file in its own folder or its temporary folder, and not a link that leads out. Names of secrets, such as `.env`, are refused.
- The log has the number and size of files, not their names.

## Order

1. **To the agent**: message, limits, storage, contract, and all kinds except images for CrewAI. The tests of the contract cover each kind.
2. **On the page**: clip, drop, paste, previews, and the checkboxes in Settings.
3. **Back from the agent**: the event, the functions for each language, pictures and downloads in the chat.
4. **Guides and examples**: one example agent that reads a CSV and returns a picture.

Agentry comes after this. Its plugin sends text only, and needs a change of its own.

## To find out first

- How large a message the A2A library lets through.
- Whether LangGraph's saved state grows too much with images in it. If so, it keeps the path and loads the image for each call.
- What each coding agent says about images when it starts.
