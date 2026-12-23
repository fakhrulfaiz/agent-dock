---
name: agent-dock-crewai
description: Use when writing, changing or repairing a CrewAI crew for agent-dock, including members, tasks, tools and the choice of a model.
---

# CrewAI in agent-dock

agent.yaml has `framework: crewai`. `entry` is a function that returns a new `Crew` and may take `model`, a ready-made `Crew`, or a `@CrewBase` class with a `crew` method.

```python
from crewai import LLM, Agent, Crew, Process, Task


def build(model: str | None) -> Crew:
    llm = LLM(model=f"deepseek/{model or 'deepseek-flash'}")  # reads DEEPSEEK_API_KEY
    writer = Agent(role="Writer", goal="Explain the topic in plain words", backstory="You write short, clear texts.", llm=llm)
    write = Task(description="Write about this topic: {topic}", expected_output="2 to 4 short paragraphs", agent=writer)
    return Crew(agents=[writer], tasks=[write], process=Process.sequential)
```

- The message fills the crew's one `{placeholder}`. With several, name it with `input: topic` in agent.yaml and fill the others in
  `before_kickoff`. Do not use `output`; the reply is the output of the last task.
- With `takes` in agent.yaml, each field fills the placeholder with its name. With `returns`, the last task must write JSON: say so in its `expected_output`.
- Give a task the results of earlier ones with `context=[research]`.
- Tools: `from crewai.tools import tool`, a decorated function with a docstring, in `tools=[...]` of the member.
- Text files of the person are part of the message; pictures and PDF only with `accepts` in agent.yaml. A tool gives a file with `give_file_and_wait(path)` from `dock_tools`, and `files()` there lists what came.
- Every message is a new run. The crew does not see what was said before.
- `human_input=True` is refused, because it waits for a terminal.
- `memory=True` mixes all conversations and sends the text to OpenAI. Do not turn it on without asking the person.
- A `@CrewBase` class works through a function: `def build(): return MyCrew().crew()`.
- Copy the version of `crewai` from an agent that already works here, such as `agents/research-crew/pyproject.toml`.
- Keep each `Agent(...)` and `Task(...)` in a variable of its own inside the function. Then a person can go on changing the crew on the picture.
