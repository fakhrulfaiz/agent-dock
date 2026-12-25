"""The agents of the OpenAI Agents SDK that hand over to each other: add, change and remove them, with their instructions and tools."""

from __future__ import annotations

from dock.edit import adk

TOOL = "from agents.decorators import tool"


class Editor(adk.Editor):
    MODELS, FLOWS = ("Agent",), ()
    LIST, INSTRUCTIONS, ABOUT, TOOL = "handoffs", "instructions", "handoff_description", TOOL
    WRAPS = None
    SHARED = True  # two agents may hand over to the same one
