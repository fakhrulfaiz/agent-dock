from google.adk.agents import LlmAgent


def build(model: str | None):
    return LlmAgent(
        name="helper",
        model=model or "gemini-2.5-flash",  # reads GOOGLE_API_KEY
        instruction="Answer the message in a few clear sentences.",
    )
