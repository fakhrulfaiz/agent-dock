import os

from agents import Agent, OpenAIChatCompletionsModel, function_tool
from openai import AsyncOpenAI

ORDERS = {"1001": "A blue lamp for 40 euros, delivered on Monday", "1002": "Two chairs for 120 euros, on their way"}


@function_tool
def find_order(number: str) -> str:
    """Looks up an order by its number."""
    return ORDERS.get(number, "There is no such order")


@function_tool(needs_approval=True)
def pay_back(number: str, euros: float) -> str:
    """Pays money back for an order."""
    return f"{euros} euros were paid back for order {number}"


def build(model: str | None) -> Agent:
    client = AsyncOpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    llm = OpenAIChatCompletionsModel(model or "deepseek-flash", client)
    orders = Agent(
        name="orders",
        model=llm,
        handoff_description="Knows where an order is and what was bought",
        instructions="Answer questions about orders. Look up the order first, and ask for its number when it is missing.",
        tools=[find_order],
    )
    refunds = Agent(
        name="refunds",
        model=llm,
        handoff_description="Pays money back",
        instructions="Look up the order, then pay back what the person paid for it. Never promise more than that.",
        tools=[find_order, pay_back],
    )
    front_desk = Agent(
        name="front_desk",
        model=llm,
        instructions="Welcome the person and hand over to the agent that knows the answer. Answer greetings yourself.",
        handoffs=[orders, refunds],
    )
    return front_desk
