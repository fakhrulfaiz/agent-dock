# Repair and test an agent

An agent can fail on a message, or answer it wrongly. This page is about finding out why, changing the code, and knowing that the change helps.

You need [editing](admin-page.md#editing). It works for every agent with code of its own, so not for a [coding agent](coding-agents.md).

To see what went wrong inside, turn on [what goes in and out of steps](agent-yaml.md#what-goes-in-and-out-of-steps) and send the message again.

## Repair a run

1. Open the run under **Runs**. Press **Repair** when it failed, or **This is wrong** when the reply is not what you want, and say what is wrong.
2. agent-dock writes a request for your [coding agent](admin-page.md#ask-a-coding-agent): the message, what was said before it, the steps, and the error or the
   reply. Read it, take out what the coding agent should not see, and press **Ask**. Nothing is sent before that.
3. The coding agent changes a copy. Press **Look at the changes**, then **Try the same message**. You see the reply from before and the new one together.
4. **Save** it, or press **It is not right yet** to go on asking.
5. **Keep as test**, so you notice when it breaks again.

A try is real. It asks the model, which can cost money, and what the agent's own code sends or changes elsewhere happens again: a mail is sent twice.
Tools of [MCP servers](mcp-servers.md) that ask you first are not used in a try; the page says which. A try works in a copy of the agent's folder, so files it writes
there are gone afterwards, and it does not show under **Runs**. Its tokens and money count for the [limits](limits.md) of the agent. It ends after `minutes`, or after 10 minutes.

A change that gives the agent another key cannot be tried before you save it.

## Tests

A test is a message, and words that the reply must or must not have. Without words it only must not fail. A question counts as a reply. Small and capital letters are the same.

Keep one from a run with **Keep as test**, or write one under **Tests**. **Run all tests** sends them one after the other, each in a new conversation.
Run them after a change, also before you save what a coding agent did.

They are in `tests.yaml` in the agent's folder, so they can go into git with it:

```yaml
- message: Taxi 30 USD
  has: ["30"]
  lacks: [error]
- message: And in euros?
  before: |
    Person: Taxi 30 USD
    Agent: That is 30 dollars.
```

`before` is what was said earlier in the conversation. Leave it out for a first message.

[Files](files.md) of a message are kept with it. **Keep as test** copies them to the folder `test-files` of the agent and names them in the test:

```yaml
- message: What is on this bill?
  files: [test-files/bill.pdf]
  has: ["42"]
```

**Add files** under **Tests** does the same for a test you write there. You can put files in the folder yourself too. Look at what is in them before the folder goes into git. Files the agent gives are shown with the result, until the next try. Only the words of the reply are checked, not these files.

In a terminal, for example before you put a new version on a server:

```sh
uv run dock test expenses
```

It ends with 0 when all passed and with 1 when not.

A model does not always say the same. Choose words that any good reply has, such as a number or a name.

## Versions

agent-dock keeps the last 100 versions of an agent's code. A new one is made when the code was changed on the page, by a coding agent, or in your own editor.
Each run says which version it used.

**Versions** lists them. Open one to see what going back would change, and press **Go back to version**. That makes a new version, so you can
go forward again. Packages in `pyproject.toml` and `agent.yaml` go back too. Tests with their files, keys and conversations stay as they are.

Files that are not text, and files with keys, are not in a version. Versions do not replace git: they are on this computer only, in the state folder.

### Newer code from a Git address

For an agent from a [Git address](admin-page.md#code-you-already-have), **Versions** also says which commit it is from. Press **Look for newer code** to ask that address.
You see what changed there since then, file by file, and choose what to take:

- A file that you did not change is chosen already.
- When you changed other lines of the same file, both changes are put together. Read the result before you take it.
- When you changed the same lines, the file is not chosen, as taking it would replace what you wrote.

**Take** makes a new version, so you can go back. Files that you leave out stay yours, and the next look begins at the newer commit. New packages are installed with the next
message, as always. agent-dock never looks by itself. An agent that was brought in from a folder, or before this was there, has no commit to compare with.
