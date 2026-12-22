from google.adk.agents import LlmAgent


def build(model: str | None) -> LlmAgent:
    llm = model or "gemini-2.5-flash"  # reads GOOGLE_API_KEY
    translator = LlmAgent(
        name="translator",
        model=llm,
        description="Translates a text into another language.",
        instruction="Translate the text into the language that was asked for. Reply with the translation only.",
    )
    proofreader = LlmAgent(
        name="proofreader",
        model=llm,
        description="Finds mistakes in a text and corrects them.",
        instruction="Correct the text. Then list what you changed, one line for each change.",
    )
    front_desk = LlmAgent(
        name="front_desk",
        model=llm,
        instruction="Find out whether the person wants a translation or a correction, and hand over. Ask when it is not clear.",
        sub_agents=[translator, proofreader],
    )
    return front_desk
