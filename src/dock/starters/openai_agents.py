import os

from agents import Agent, OpenAIChatCompletionsModel
from openai import AsyncOpenAI


def build(model: str | None) -> Agent:
    client = AsyncOpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    llm = OpenAIChatCompletionsModel(model or "deepseek-flash", client)
    agent = Agent(
        name="helper",
        model=llm,
        instructions="Answer the message in a few clear sentences.",
    )
    return agent
