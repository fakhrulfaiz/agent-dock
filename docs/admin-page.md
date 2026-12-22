# The web page

agent-dock has a small web page of its own. Start the service and open <http://127.0.0.1:8790>.

Sign in with the value of `DOCK_TOKEN`. The browser keeps it until you close the tab or sign out.

## Agents

![The list of agents](images/agents.png)

The list shows every folder in `agents/` and its state:

- **Ready**: you can send it a message.
- **Needs a key**: an environment variable from its `env` list has no value.
- **Failed**: something is wrong with the agent. The reason is written below.

A mistake in an agent's code shows up after its first message, or after `uv run dock check <id>`.

## Chat with an agent

![An agent asking a question](images/question.png)

Click an agent and write a message. Enter sends it, Shift+Enter starts a new line.

You see each step as it happens, then the reply and the number of tokens, if the agent reports it.
When an agent asks a question, your next message is the answer. If the agent offers several models,
choose one under the message box.

**Stop** ends the work. **New conversation** starts over. The page does not keep old conversations:
a reload starts a new one.

## Running

Everything the service is working on now, including messages from your apps and from Agentry. You
can stop any of it here.

## Errors

The last 50 errors since the service started. The full details of an error are in the terminal
where the service runs.
