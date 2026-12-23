# Run again from a step

A late step failed, or you changed its code. The steps before it were fine, and running them once more costs time and money. So begin with that step:
open the run under **Runs**, and press the round arrow beside the step. That step and those after it run with the code as it is now, in a new conversation.
The earlier conversation stays as it was.

- The steps before it do not run. Their results are taken from the earlier run.
- What the steps do elsewhere happens again, such as sending an email.
- When a step asked you a question, it asks again.
- It works as long as the run is under **Runs** and the agent still has the step. When too much has changed, it says so.

## What you can begin with

| Agent | Steps with an arrow |
|---|---|
| LangGraph | Every node of the graph. Nodes that ran side by side run again together. A node inside a graph that is itself a node has no arrow; choose that node |
| CrewAI | Every task of the crew. Work that one member gave to another has no arrow; choose the task |
| Google ADK | An agent, those it handed over to, and their tools. In a chain or a loop: each agent directly in it, and their tools. Agents side by side run again together. In a Workflow: each node, but not the tools inside it |
| Pydantic AI | The agent, and each of its tools |
| OpenAI Agents SDK | Every agent that took part, and each of their tools |

Beginning with a **tool** uses what the model asked for then: the tool runs with the same input, and the model is only asked about the result. This is the
cheapest way to try a tool that you just repaired. Tools that the model asked for together run again together.

Beginning with an **agent** asks its model anew, with everything that was said before.

Python functions, agents in other languages, coding agents and agents somewhere else have no arrow. Press **Run again** to send them the whole message once more.

## Good to know

- To do this, agent-dock keeps what was said in the latest 200 runs of an agent, in its folder for saved state on your computer. For crews that is what each task gave.
- When the computer or agent-dock stopped in the middle of a run, LangGraph, CrewAI and Google ADK can still go on with the step where it ended. Pydantic AI and the
  OpenAI Agents SDK cannot, as they keep the steps when the run ends. A run that failed or that you stopped is fine with all of them.

## From a program

A program does the same over [A2A](use-from-your-app.md#a2a) with the token of agent-dock: a message with a new `contextId`, and in its `metadata`
`"again": {"run": "<id of the run>", "step": "<id of the step>"}`. Both ids are in `GET /agents/<id>/runs/<run>`; a step with `"again": false` cannot be chosen, and
neither can one with a `parent` and without `"again": true`. The text of the message is not used.
