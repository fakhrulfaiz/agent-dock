from crewai import LLM, Agent, Crew, Process, Task


def build(model: str | None) -> Crew:
    llm = LLM(model=f"deepseek/{model or 'deepseek-flash'}")  # reads DEEPSEEK_API_KEY
    researcher = Agent(
        role="Researcher",
        goal="Collect the facts that matter about the topic",
        backstory="You are careful. You say when you are not sure, and you never invent sources.",
        llm=llm,
    )
    writer = Agent(
        role="Writer",
        goal="Explain the topic in plain words",
        backstory="You write short, clear texts for people who are new to a topic.",
        llm=llm,
    )
    research = Task(
        description=(
            "List what a reader should know about this topic: {topic}\n"
            "Use your own knowledge only. You cannot search the web."
        ),
        expected_output="5 to 10 short points. Mark the ones that may be out of date.",
        agent=researcher,
    )
    write = Task(
        description="Write an answer about this topic from the research: {topic}",
        expected_output="A clear answer of 2 to 4 short paragraphs, in the language of the topic.",
        agent=writer,
        context=[research],
    )
    return Crew(agents=[researcher, writer], tasks=[research, write], process=Process.sequential)
