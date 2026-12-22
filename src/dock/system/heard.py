"""What a program writes to stderr, passed on to the service log."""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import io
import sys
from collections.abc import Callable


async def to_log(source: asyncio.StreamReader, heard: Callable[[str], None] | None = None) -> None:
    text = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")("replace"), translate=True)
    with contextlib.suppress(ConnectionError):
        while data := await source.read(65536):
            words = text.decode(data)
            if heard is not None:
                heard(words)
            if sys.stderr is not None:
                with contextlib.suppress(OSError, ValueError):  # nobody reads the log any more; keep emptying the pipe
                    sys.stderr.write(words)
                    sys.stderr.flush()
