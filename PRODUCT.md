# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

A developer who runs their own agents on their own computer, under Linux or Windows. They write agents in Python (LangGraph, CrewAI
or a plain function) or use coding agents such as OpenCode. They open the page to try an agent, watch it work, find out why something
went wrong, and change it.

Small teams and people who do not code are not the main audience.

## Product Purpose

agent-dock runs agents of any kind and gives one way to talk to all of them. The person sees and controls what an agent does.

What the page is for, most important first:

1. **See what the agent does**, and **build and change agents**. These two are equally important.
2. **Chat.** It is there to test an agent and to get a job done with it. It supports the other two and does not lead.

It succeeds when the person can tell what an agent did, where it failed and what to change, without leaving the page.

## Positioning

Any agent, in any language, with one way to talk to it, and you see and control what it does. Every agent runs in its own process with
its own packages. It works alone, or behind Agentry.

## Operating Context

- The page is open next to a code editor and a terminal, on a computer screen. The same files may be changed in the editor meanwhile.
- Work goes in a circle: change the agent, check it, send a test message, watch the steps, read the run, change it again.
- Runs can take from milliseconds to many minutes, can have steps at the same time, and can stop to ask the person a question.
- Other apps can call the same agents over A2A, so runs can appear that were not started on the page.

## Capabilities and Constraints

- An agent has these parts on the page: its graph or crew, or the work of a coding agent; code; runs; settings; chat. There is also a form for a new agent, and
  the activity of all agents.
- A kind of agent says what it can do. The page shows only that, and never pretends. A coding agent has no graph.
- Editing on the page is off until the person turns it on with `DOCK_EDIT`. The page must also make sense without it.
- The page needs no internet, loads nothing from outside, and sends data nowhere except to the service.
- The content policy is strict: no inline scripts. Text from agents is never treated as HTML.
- People who install agent-dock do not need Node.
- Words: agent, run, step, conversation, kind.
- Not planned: a task board, a scheduler, company or organisation features.

## Brand Commitments

- The name is agent-dock. The page says "Agent dock".
- The page should feel related to Agentry, while it also stands alone for people who do not have Agentry.
- Voice: plain, simple English in short sentences. One plain sentence for a problem; the details go to the log.

## Evidence on Hand

- Working examples in `agents/`. `trip-planner` and `approve-expense` run without a key; `trip-planner` has steps at the same time,
  an inner graph, retries and questions.
- Screenshots in `docs/images/`.
- There are no testimonials, user numbers or benchmarks. Do not invent them.

## Product Principles

1. **Show what really happened.** Never show a step, a state or an ability that the agent did not report.
2. **From problem to cause to change.** An error leads to the step and the line, and from there to the place where it is fixed.
3. **One page for every kind.** A new kind of agent needs no screen of its own unless it can do something new.
4. **Chat serves the work.** It is close at hand for a test, and can be put away.
5. **Useful alone.** Nothing on the page needs Agentry.

## Accessibility & Inclusion

- Everything works with the keyboard and with a screen reader. Target: WCAG AA.
- Light and dark are both fully supported.
- A state is never shown by colour alone.
- Phones have low priority: the page must not break on a small screen, but design for a computer first.
