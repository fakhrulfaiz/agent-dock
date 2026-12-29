# Run again from a step

A late step failed, or you changed its code. The steps before it were fine, and running them once more costs time and money. So begin with that step:
open the run under **Runs**, and press the round arrow beside the step. That step and those after it run with the code as it is now, in a new conversation.
The earlier conversation stays as it was.

- The steps before it do not run. Their results are taken from the earlier run.
- What the steps do elsewhere happens again, such as sending an email.
- When a step asked you a question, it asks again.
- It works as long as the run is under **Runs** and the agent still has the step. When too much has changed, it says so.

## Change the state first

*LangGraph.* What would the agent have done with another draft, or another decision? Open the run under **Runs**, press a step that is done, and under **State** press **Edit**.
Change what you like and press **Continue from here**. That step does not run again: the run goes on after it, in a new conversation, with your values.

- Text is changed as text, messages one by one, everything else as JSON. A value that does not fit the agent's code is refused, with the reason.
- Your value replaces the old one, also in a field that normally adds up.
- A router after the step decides anew, with your values.
- When steps ran side by side, the others keep what they gave.
- A value that was too long to be kept whole, or is hidden because it looks like a key, cannot be changed.

## Stop at a step

*LangGraph.* Press a node on the graph, then **Pause**, and choose before or after it. A yellow mark shows it. Runs from this page then wait there:

- **Continue** goes on.
- **State** opens the run at the last step, to look at the state and change it.
- Any other message drops the waiting work and starts from the top.

Pauses are yours alone: they stay in this tab, until you press them off or close it. Your apps and other people never stop there. A node inside a graph that is itself a node cannot be paused at.

## Try one node alone

*LangGraph.* Press a node on the graph, then **Try**. Fill in the state it reads and press **Run**: only that node runs, and you see what it wrote and which node would come next.

- When the graph shows a run, the form is filled in with what the node got there. Change one value and compare.
- The fields the node reads come first, the rest is under **other fields**. An empty field is left out, or stays as it was in that run.
- The node is real: its model costs money, and its tools do what they do.
- A node that asks something asks here too. After your answer it still ends after this node.
- When the choice of the next node fails, for example because a field is empty, it says so. What the node wrote is still there.
- Each try is a run of its own, called *Only write*, under **Runs**. The conversation in the chat stays as it was.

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

With LangGraph, `"only": {"node": "write", "state": {"topic": "delivery"}}` in the metadata of a new conversation runs that one node. With `"from": {"run": "…", "step": "…"}` in it, the state
is the one before that step, with your values in it. The answer is `{"wrote": {…}, "next": ["send"]}`, with `unclear` when the next node could not be chosen.

With LangGraph, `"state": {"draft": "…"}` in `again` goes on after that step with these values. In the metadata of any message, `"pause": {"before": ["send"], "after": []}`
waits at those nodes, and `"more": {"customer": "Anna"}` fills other fields of the state at the start. Numbers in the metadata of A2A have no whole ones,
so `state` (in both) and `more` may also be a text with the JSON in it.
