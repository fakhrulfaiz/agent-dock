import os

from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.deepseek import DeepSeekProvider


def build(model: str | None) -> Agent:
    llm = OpenAIChatModel(model or "deepseek-flash", provider=DeepSeekProvider(api_key=os.environ["DEEPSEEK_API_KEY"]))
    agent = Agent(
        llm,
        name="helper",
        instructions="Answer the message in a few clear sentences.",
    )
    return agent
