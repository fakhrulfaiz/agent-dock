# --- current_time_imports
from datetime import datetime
from zoneinfo import ZoneInfo
# --- current_time
@tool
def current_time(time_zone: str = "UTC") -> str:
    """The date and time now. time_zone is a name such as Europe/Paris."""
    try:
        now = datetime.now(ZoneInfo(time_zone))
    except (KeyError, ValueError, OSError):
        return f"There is no time zone '{time_zone}'"
    return now.strftime("%A %d %B %Y, %H:%M %Z")
# --- calculator_imports
import ast
import operator
# --- calculator
OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.UAdd: operator.pos, ast.USub: operator.neg,
}


@tool
def calculator(expression: str) -> str:
    """Works out a sum such as (3 + 4) * 2.5. It knows + - * / // % ** and brackets."""

    def value(node):
        # Walks the parsed sum and knows nothing but numbers and the operators above. It never runs the text.
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](value(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            left, right = value(node.left), value(node.right)
            if abs(left) > 1e100 or abs(right) > 1e100 or (isinstance(node.op, ast.Pow) and abs(right) > 100):
                raise ValueError("The numbers are too large")
            return OPERATORS[type(node.op)](left, right)
        raise ValueError("Only numbers and + - * / // % ** are allowed")

    if len(expression) > 500:
        return "The sum is too long"
    try:
        return str(value(ast.parse(expression.strip(), mode="eval").body))
    except (SyntaxError, ValueError, ArithmeticError, TypeError) as error:
        return f"Cannot work that out: {error}"
# --- fetch_page_imports
import http.client
import ipaddress
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
# --- fetch_page
MAX_BYTES, MAX_TEXT, MAX_REDIRECTS, TIMEOUT = 1_000_000, 8_000, 5, 15


def public_address(host: str, port: int) -> str:
    """The address to connect to. Refuses this computer and private networks."""
    found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    for text in found:
        ip = ipaddress.ip_address(text.split("%")[0])
        inner = ip.version == 6 and (
            ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96")
        )
        if inner or not ip.is_global or ip.is_multicast:
            raise ValueError("this address is not on the public internet")
    return sorted(found, key=lambda text: ":" in text)[0]


class Text(HTMLParser):
    """Collects the words of a page."""

    def __init__(self):
        super().__init__()
        self.words, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style", "noscript")

    def handle_endtag(self, tag):
        self.hidden = max(0, self.hidden - (tag in ("script", "style", "noscript")))

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.words.append(" ".join(data.split()))


def get(url: str) -> tuple[int, str, str, bytes]:
    """One request, to the very address that was checked. Returns status, redirect, type and content."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("only http and https addresses work")
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    if port not in (80, 443):
        raise ValueError("only the ports 80 and 443 work")
    connection = http.client.HTTPConnection(parts.hostname, port, timeout=TIMEOUT)
    connection.sock = socket.create_connection((public_address(parts.hostname, port), port), TIMEOUT)
    try:
        if secure:
            connection.sock = ssl.create_default_context().wrap_socket(connection.sock, server_hostname=parts.hostname)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        connection.request("GET", path, headers={"User-Agent": "fetch-page", "Accept": "text/html, text/plain"})
        response = connection.getresponse()
        kind = response.getheader("Content-Type", "")
        return response.status, response.getheader("Location", ""), kind, response.read(MAX_BYTES)
    finally:
        connection.close()


@tool
def fetch_page(url: str) -> str:
    """The text of a public web page."""
    try:
        for _ in range(MAX_REDIRECTS + 1):
            status, location, kind, content = get(url)
            if status not in (301, 302, 303, 307, 308) or not location:
                break
            url = urljoin(url, location)  # checked again, like the first
        else:
            return "The page redirects too often"
    except (OSError, ValueError, http.client.HTTPException) as error:
        return f"Could not open the page: {error}"
    if status != 200:
        return f"The page answered with status {status}"
    text = content.decode("utf-8", "replace")
    if "html" in kind:
        page = Text()
        page.feed(text)
        text = "\n".join(page.words)
    return text[:MAX_TEXT]
