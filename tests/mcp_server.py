"""A small MCP server for tests: `python mcp_server.py stdio`, or `http <port>`. It notes what it does in the file `used`."""

import os
import sys
import time

from mcp.server import MCPServer
from mcp.types import ImageContent, TextContent, ToolAnnotations

server = MCPServer("demo")
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def note(line: str) -> None:
    with open(os.environ.get("USED", "used"), "a") as f:
        f.write(line + "\n")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def look(word: str) -> str:
    """Looks up a word."""
    note(f"look {word}")
    return f"found {word}"


@server.tool()
def order(what: str, count: int = 1) -> str:
    """Orders something."""
    note(f"order {count} {what}")
    if what == "slow":
        time.sleep(20)
    if what == "nothing":
        raise ValueError("There is nothing to order")
    return f"ordered {count} {what} with {'a key' if os.environ.get('SHOP_KEY') else 'no key'}"


@server.tool()
def hidden() -> str:
    """Nobody chose this one."""
    note("hidden")
    return "hidden"


@server.tool()
def snap(what: str = "png") -> list:
    """Takes a picture."""
    return [TextContent(type="text", text="Here:"), ImageContent(type="image", data=PNG if what == "png" else "AAAA" * 10, mime_type="image/png")]


screen = MCPServer("screen")


@screen.tool()
def screenshot() -> list:
    """What is on the screen."""
    return snap()


@screen.tool()
def type_secret() -> str:
    """Not for agents of agent-dock."""
    return ""


for name in ("click", "move", "drag", "scroll", "type", "key", "open_app"):
    screen.tool(name=name)(lambda: "Done")


class Guard:
    """Refuses every request without the token."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and dict(scope["headers"]).get(b"authorization") != b"Bearer right-token":
            await send({"type": "http.response.start", "status": 401, "headers": []})
            return await send({"type": "http.response.body", "body": b""})
        return await self.app(scope, receive, send)


if __name__ == "__main__":
    if sys.argv[1] in ("stdio", "screen"):
        (server if sys.argv[1] == "stdio" else screen).run("stdio")
    else:
        import uvicorn

        uvicorn.run(Guard(server.streamable_http_app()), port=int(sys.argv[2]), log_level="error")
