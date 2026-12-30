# Repair and test an agent

An agent can fail on a message, or answer it wrongly. This page is about finding out why, changing the code, and knowing that the change helps.

You need [editing](admin-page.md#editing). It works for every agent with code of its own, so not for a [coding agent](coding-agents.md).

To see what went wrong inside, open the run under **Runs** and read [what went in and out of each step](agent-yaml.md#what-goes-in-and-out-of-steps).

## Repair a run

1. Open the run under **Runs**. Press **Repair** when it failed, or **This is wrong** when the reply is not what you want, and say what is wrong.
2. agent-dock writes a request for your [coding agent](admin-page.md#ask-a-coding-agent): the message, what was said before it, the steps, and the error or the
   reply. Read it, take out what the coding agent should not see, and press **Ask**. Nothing is sent before that.
3. The coding agent changes a copy. Press **Look at the changes**, then **Try the same message**. You see the reply from before and the new one together.
4. **Save** it, or press **It is not right yet** to go on asking. For tests, [Improve](#improve-until-the-tests-pass) does this by itself.
5. **Keep as test**, so you notice when it breaks again.

A try is real, unless you [practice](#practice-runs). It asks the model, which can cost money, and what the agent's own code sends or changes elsewhere happens again: a mail is sent twice.
Tools of [MCP servers](mcp-servers.md) that ask you first are not used in a try; the page says which. A try works in a copy of the agent's folder, so files it writes
there are gone afterwards, and it does not show under **Runs**. Its tokens and money count for the [limits](limits.md) of the agent. It ends after `minutes`, or after 10 minutes.

A change that gives the agent another key cannot be tried before you save it.

## Tests

A test is a message, and words that the reply must or must not have. Without words it only must not fail. A question counts as a reply. Small and capital letters are the same.
A model does not always say the same, so choose words that any good reply has, such as a number or a name.

Keep one from a run with **Keep as test**, or write one under **Tests**. **Run all tests** sends them one after the other, each in a new conversation.
Run them after a change, also before you save what a coding agent did.

A coding agent that you **Ask** does not get your tests, so it cannot write code that fits only their words.

### Let a coding agent suggest tests

Under **Tests**, press **Suggest tests**, and say what matters most if you like. The [coding agent chosen in Ask](admin-page.md#ask-a-coding-agent) reads the code and suggests
up to 8 tests. Untick those you do not want, press **Add**, look at them, and press **Save**. Nothing is saved before that.

- It gets the code and your words, not your runs and not the tests you have. One with the same message as yours is left out.
- It costs at most $0.25, when the coding agent tells its cost, and ends after 15 minutes. It does not run your agent.
- It does this in a conversation of its own, so **Ask** and **Improve** do not know these tests from it. What it changes in its copy meanwhile is taken back. **Ask** waits until it is done.
- It can misread what your agent is for, and it is told to avoid messages that send or delete something, which is no guarantee. Read them before you run them.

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

**Add files** under **Tests** does the same for a test you write there. You can put files in the folder yourself too. Look at what is in them before the folder goes into git. Files the agent gives are shown with the result, until the next try. Only the reply is checked, not these files.

### More checks

A test can look at more than words. On the page these are behind **More checks**:

```yaml
- message: Order two green cups
  uses: [search, order]
  avoids: [delete_order]
  within: {seconds: 20, tokens: 5000, dollars: 0.02}
  judge: It names the total and asks before it pays
  times: 5
  passes: 4
```

| Field | What it checks |
|---|---|
| `uses` | Steps or tools that must run |
| `avoids` | Steps or tools that must not run |
| `returns` | For an agent that [returns an object](agent-yaml.md#json-in-and-out): fields and the values they must have, such as `{allowed: true}`. Other fields may be there too |
| `within` | The most that one message may take: `seconds`, `tokens`, `dollars`, or some of them. `dollars` needs the [price of the model](limits.md#prices) |
| `judge` | One sentence about what a good reply does. [A model decides](#let-a-model-judge) whether it is so |
| `times` | How often the message is sent, 1 to 20, each time in a new conversation |
| `passes` | How many of these must pass. Without it, all of them |
| `practice` | The file with the answers for a [practice run](#practice-runs). **Keep as test** writes it |

When a test fails, you see the first thing that was wrong, and below it what else was. With `times` you see every reply.

What cannot be checked does not pass, and the test says why:

- Names of steps are those under **Work**, names of tools those in the code. Write the agent's own tools exactly as in the code; for all others small and capital letters are the same.
- A tool that asks you first is not used in a try. When the agent wanted it, `uses` counts that as used, and `avoids` as a failure.
- A [function](python-agents.md) or a [program](any-language.md) tells its steps itself. What it does not tell, no test can know. That is so for `avoids` too:
  when a function uses a tool of its own and says nothing, the test does not see it. A program that never tells its steps cannot be tested with either.
- Tokens are known for the same agents as [for limits](limits.md#when-tokens-and-money-are-checked).

### Practice runs

A practice run plays the answers that models and tools gave before. It is free, goes the same way each time, needs no keys, and no tool runs, so no mail is sent twice.
Use it to see whether your code still works after a change. It does not show whether the AI answers well: for that, run the tests for real now and then.

- **On a run:** press the dumbbell. The new reply stands beside the one from then.
- **On a change that is not saved:** press the dumbbell beside **Try the same message**.
- **On your tests:** **Practice** runs all tests that were kept from a run.
- **In a terminal, or on GitHub for each change:** `uv run dock test my-agent --practice`

**What if a tool fails?** Open **Practice answers** in the test. Press the cross on a tool, or write another answer. The model has a kept answer too, so also write what it should say then.

The answers are in `test-files` in the agent's folder. They have what models and tools said, and what went into tools, but not what your models were asked. Read them before the folder goes into git.

What to know:

- When the agent asks its model or a tool more often than before, there is no answer, and the test fails and says so. Keep a new run when the change is meant to do that.
- `judge`, `times`, and tokens and dollars under `within` are left out, and so is the [check of its answers](check-answers.md).
- Only the answer of a tool is played, not what else it did, such as changing the state of the agent.
- What your code does outside of a tool still happens. It cannot reach the internet, apart from downloads of models from Hugging Face, but it can reach a database on this computer, and a program that it starts can go anywhere. Embeddings are made up.
- It works for LangGraph, CrewAI, Google ADK, OpenAI Agents, Pydantic AI and Python functions, with models that are asked in the way of OpenAI, Anthropic, Gemini or Ollama. It does not work
  for coding agents, programs in other languages, agents in a sandbox, and a run in which a tool waited for your yes.
- Runs from before this version may lack answers. Run the message once more, and keep that.

### Let a model judge

Words cannot say whether a reply is polite, or answers the question. With `judge`, a model reads the reply and says yes or no, with a reason that you see. This costs money and
it can be wrong, so use it only where words do not do, and nothing is judged unless you write it into a test.

The message, the reply and your sentence go to the provider of the judge, and nothing else does: no files, and not what was said before. That is the
agent's own [connection](keys.md#keep-a-key-away-from-the-agent) and model. To take another one, or when the agent has no connection, name it in `agent.yaml`:

```yaml
judge: {connection: deepseek, model: deepseek-flash}
```

`connection` is `deepseek`, `openai` or `gemini`, and its key is the one under **Keys and accounts**. When the judge cannot be asked, the test does not pass. What it uses counts for the
[limits](limits.md) of the agent, but not for `within`. A reply can try to talk the judge into a yes, so do not let it alone decide about something important.

### Improve until the tests pass

**Improve** under **Tests** lets your [coding agent](admin-page.md#ask-a-coding-agent), such as Claude Code, work until the tests pass:

1. The tests run on the agent as it is, or on the change that is not saved yet.
2. The coding agent gets the messages that fail, the reply and why it does not pass. It changes the copy.
3. The tests run again with that change. It is kept when more of them pass, and taken back when not or when the agent does not load. Then the next round begins.

You choose the most rounds, up to 5. It also stops when all tests pass, after two rounds without a gain, and when the coding agent changes nothing. **Stop** ends it at once and leaves
what helped so far. Nothing is saved: **Look at the changes**, then **Save** it or not.

The button says how many messages the tests send at most. What the coding agent itself uses comes on top, and goes to your own account with it. Two things to know before you press it:

- Its code runs before you have read it, in a copy of the folder, but with your rights and the keys of the agent.
- Without practice, each run of the tests is [real](#repair-a-run). Do not use it for an agent that sends mail or changes something elsewhere, unless that asks you first.

**With practice** the rounds are free: models and tools give the [answers that were kept](#practice-runs), and no tool runs. It is on when all tests have such answers. It helps when the code around the
model is wrong. A better instruction to a model shows no effect there, so turn it off for that. Try the result for real before you save it. What the coding agent itself uses still goes to your account.

When the coding agent asks for a yes, the round waits for you. Keep the page open: when it is closed, no other round begins.
More passing tests can also be chance. Set `times` for a test that does not always go the same way, so a round counts how often it passed.

### Improve a harness

For a [harness](harness.md), **Improve** works in another way. It takes the idea from [harness2](https://github.com/google-research/harness2): what helps is found by trying, one change at a time.

1. The tests run on the harness as it is, each as often as you choose. One try proves little.
2. The coding agent makes one change to **how it works** (`harness.py`, `harness.yaml`, `tools.py`, `subagents/`), and, without that one, one change to **what it knows** (`instructions.md`, `skills/`). For
   each it says at which moment in a run it helps. No change is an answer too.
3. The same tests run with each change alone, and with both together.
4. The one with the most tries that passed waits as a change that is not saved, when that is more than now and no fewer tests pass. **Look at the changes**, then save it or not.

- It goes on when the page is closed.
- **The limit in US dollars** counts the tests and the coding agent. When it is reached, it ends with what is known by then. Of a model without a price, or a coding agent on a subscription, nobody knows the cost: then the page says
  what the limit does not count. The button says how many messages it sends at most.
- **"This difference can be chance"** shows when harnesses that are equally good would differ this much in more than 1 of 20 cases.
- Tests that are kept back run at the end, before and with the best change. The coding agent never hears of them.
- It cannot let the harness do more without asking, and changes to `agent.yaml`, packages, memory and `work` are taken back.
- `lessons.md` in the harness keeps what was tried and whether it helped, and the coding agent reads it the next time. It is one of the changes, so it stays when you save.

The tests run code of the coding agent before you have read it, in a copy, but with your rights. A harness that works in a folder of yours and changes files there without asking is refused.

### Tests that are kept back

A coding agent that knows a test can write code that fits only this test. Turn on **Keep it back from coding agents** for some of them, or write it in the file:

```yaml
- message: Hotel 80 CHF
  has: ["80"]
  kept_back: true
```

**Improve** never names such a test. At its end it runs them on the agent as it was and with the change, and shows both numbers. Fewer than before means that the change fits only the
tests it knew. A coding agent outside this page does not get them from agent-dock either, but one that may read the agent's folder can open the file.
When you tell it yourself what a test that was kept back says, that test proves nothing any more.

## Compare two versions or models

**Compare** under **Tests** runs all tests on two sides and shows them next to each other: what passed, the time, the tokens and the cost, and where only one of them passes.
Each side is a version of the agent and one of its `models`. A version is the agent as it is now, an earlier one, or a change that is not saved yet.
**Compare with tests** under **Versions** begins with that version, and **Compare** in **Ask** with the change.

The button says how many messages it sends: each test, its `times`, for both sides. The two take turns, so that a slow moment of the provider meets both. You can stop it.

It works like [a try](#repair-a-run): in copies, with the limits and keys of the saved agent, and without tools that ask you first. The tests are those of now, and the judge is the
same for both. An earlier version that needs a key the agent no longer has cannot be compared. The result is there until the next try, or until agent-dock stops.

A side can also be the agent [without the check of its answers](check-answers.md), so you see what the check gives and what it costs.

A small difference can be chance, and then the page says so. Choose more **Tries of each test** before you decide between two models. The share of tries that must pass stays that of the test.

## Compare several agents

To find out which [architecture](admin-page.md#architectures) fits your work, make the same agent with two or more of them. Then choose the others under **Compare**. All of them get the tests of this agent, one after the other, up to ten agents.

The table shows for each how many tests passed, how often it asked the model, the tokens, the cost and the time. An agent that is a little better and takes five times as many requests is not always the better one.

Give all of them the same model, or you compare models. Leave out tests with `uses`, unless the agents have the same tools and steps.

## Tests in a terminal

For example before you put a new version on a server:

```sh
uv run dock test expenses
```

It ends with 0 when all passed and with 1 when not.

`--compare` runs them on two sides: the one you name, and the agent as it is now. A side is the number of a version, `now`, or `change` for the one that is not saved, and `@` with a model if you like:

```sh
uv run dock test expenses --compare 12
uv run dock test expenses --compare now --with now@deepseek-v4-pro --times 5
uv run dock test expenses --compare now-unchecked
```

`-unchecked` after a side leaves out the [check of its answers](check-answers.md). `--agents` gives the tests to [several agents](#compare-several-agents):

```sh
uv run dock test expenses --agents expenses-react,expenses-plan
```

It says first how many messages it sends. It ends with 1 when the second side passes fewer tests than the first.

## Tests over HTTP

These need `DOCK_EDIT=1` and the token of agent-dock. Tokens of apps cannot use them.

| Request | What it does |
|---|---|
| `GET /agents/<id>/tests` | The tests, and which model judges |
| `POST /agents/<id>/tests` | Keeps one more test, with the fields above |
| `POST /agents/<id>/trial` with `{"tests": true}` | Runs them. `"kept_back": true` runs only those that are kept back, `false` only the others |
| `POST /agents/<id>/trial` with `{"tests": true, "sides": [{"version": 12}, {"model": "deepseek-v4-pro"}]}` | Compares. `times` sends each test at least so often. A side has `version`, or `"changed": true` for the change that is not saved, and `model`. `{}` is the agent as it is, and `"unchecked": true` leaves out its check |
| `POST /agents/<id>/trial` with `{"tests": true, "agents": ["writer", "planner"]}` | Compares it with these agents |
| `POST /agents/<id>/improve` with `{"money": 1, "times": 3}` | Improves a harness. `GET` says how it goes, `DELETE` stops it, or forgets it when it is over |
| `GET /agents/<id>/trial` | How it goes, and the results. `sides` has both when it compares |
| `DELETE /agents/<id>/trial` | Stops it |

Only one of them runs at a time for each agent.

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
