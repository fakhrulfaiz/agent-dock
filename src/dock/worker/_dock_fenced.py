"""Runs inside a fence (dock.fence): opens the ports that lead out, then becomes the program.

    python _dock_fenced.py PORT=SOCKET ... in:PORT=SOCKET -- command ...

The inside has no network. A connection to one of these ports goes to the Unix socket beside it, where agent-dock listens. With `in:` it is the
other way round: we listen on the socket, and pass to the port that a server of the agent has here.
Only the standard library, and nothing of agent-dock.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import sys


async def pipe(source: asyncio.StreamReader, target: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await source.read(65536):
            target.write(data)
            await target.drain()
        if target.can_write_eof():
            target.write_eof()


def passing_to(path: str):
    async def one(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        other = None
        try:
            from_there, other = await asyncio.open_unix_connection(path)
            await asyncio.gather(pipe(reader, other), pipe(from_there, writer), return_exceptions=True)
        except OSError:
            pass
        finally:
            for end in (writer, other):
                if end is not None:
                    end.close()

    return one


def passing_in(port: int):
    async def one(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        other = None
        try:
            from_there, other = await asyncio.open_connection("127.0.0.1", port)
            await asyncio.gather(pipe(reader, other), pipe(from_there, writer), return_exceptions=True)
        except OSError:
            pass
        finally:
            for end in (writer, other):
                if end is not None:
                    end.close()

    return one


async def serve(listening: list[tuple[socket.socket, str]]) -> None:
    for one, path in listening:
        if isinstance(path, int):
            await asyncio.start_unix_server(passing_in(path), sock=one)
        else:
            await asyncio.start_server(passing_to(path), sock=one)
    await asyncio.Event().wait()


def main() -> None:
    split = sys.argv.index("--")
    ports, command = sys.argv[1:split], sys.argv[split + 1:]
    listening = []
    for pair in ports:
        port, _, path = pair.partition("=")
        if port.startswith("in:"):
            one = socket.socket(socket.AF_UNIX)
            one.bind(path)
            one.listen(128)
            listening.append((one, int(port[3:])))
            continue
        one = socket.socket()
        one.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        one.bind(("127.0.0.1", int(port)))
        one.listen(128)  # open before the program starts
        listening.append((one, path))
    if os.fork() == 0:
        if os.fork():  # so that the program has no child that it does not know of
            os._exit(0)
        os.setsid()
        nothing = os.open(os.devnull, os.O_RDWR)
        for stream in (0, 1, 2):  # it must not hold the pipes to agent-dock open
            os.dup2(nothing, stream)
        asyncio.run(serve(listening))
        os._exit(0)
    os.wait()
    for one, _ in listening:
        one.close()
    try:
        os.execvp(command[0], command)
    except OSError as error:
        print(f"{command[0]} could not be started: {error.strerror}", file=sys.stderr)
        sys.exit(127)


if __name__ == "__main__":
    main()
