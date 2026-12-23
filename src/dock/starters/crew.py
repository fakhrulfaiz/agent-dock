import os

from crewai import LLM, Agent, Crew, Process, Task


def build(model: str | None) -> Crew:
    llm = LLM(model=model or "deepseek-flash", provider="deepseek", api_key=os.environ["DEEPSEEK_API_KEY"])
    helper = Agent(
        role="Helper",
        goal="Answer the message",
        backstory="You write short, clear answers.",
        llm=llm,
    )
    answer = Task(
        description="Answer this message: {message}",
        expected_output="A short answer.",
        agent=helper,
    )
    return Crew(agents=[helper], tasks=[answer], process=Process.sequential)
