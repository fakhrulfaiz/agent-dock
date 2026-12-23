import json
import os
from pathlib import Path

from pydantic_ai import Agent, Tool
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.deepseek import DeepSeekProvider

FILE = Path(__file__).with_name("reminders.json")


def read() -> list[str]:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []


def list_reminders() -> list[str]:
    """All reminders, in order."""
    return read()


def add_reminder(text: str) -> str:
    """Adds a reminder to the end of the list."""
    FILE.write_text(json.dumps([*read(), text]), encoding="utf-8")
    return "Added"


def delete_reminder(text: str) -> str:
    """Deletes one reminder. text is exactly as in the list."""
    left = [one for one in read() if one != text]
    if len(left) == len(read()):
        return "There is no such reminder"
    FILE.write_text(json.dumps(left), encoding="utf-8")
    return "Deleted"


def build(model: str | None) -> Agent:
    llm = OpenAIChatModel(model or "deepseek-flash", provider=DeepSeekProvider(api_key=os.environ["DEEPSEEK_API_KEY"]))
    keeper = Agent(
        model=llm,
        name="keeper",
        instructions="You keep the person's reminders. Use the tools for every change, and keep your answers short.",
        tools=[list_reminders, add_reminder, Tool(delete_reminder, requires_approval=True)],
    )
    return keeper
