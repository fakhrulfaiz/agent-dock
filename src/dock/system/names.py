"""Which file names Windows takes as they are. Apart from `windows.py`, so that it can be tested everywhere."""

import re

# With any ending: NUL.txt is NUL too, and so is "NUL .txt".
DEVICE = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|(com|lpt)[1-9¹²³]) *([.:]|$)", re.IGNORECASE)
NOT_ALLOWED = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def good_on_windows(name: str) -> bool:
    """Not a device (NUL, COM1.txt), a stream or a drive (a:b), and nothing Windows would cut off or refuse."""
    return bool(name) and not (DEVICE.match(name) or NOT_ALLOWED.search(name) or name.endswith((".", " ")))
