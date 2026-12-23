from contextlib import suppress
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from ipaddress import ip_address, ip_network
import re
import socket
from threading import Timer
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from pydantic import Field

from .tools import Tool, ToolArguments, ToolError


FETCH_TIMEOUT = 8
MAX_REDIRECTS = 3
MAX_BYTES = 2 * 1024 * 1024
MAX_CONTENT = 4_000
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_GLOBAL_IPV6 = ip_network("2000::/3")
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9][a-z0-9-]{0,62}", re.I)
_BOT_PHRASES = (
    "verifying your request", "verify you are human", "verify you are a human", "just a moment",
    "attention required", "access denied", "captcha", "are you a robot", "unusual traffic",
    "enable javascript and cookies", "checking your browser",
)
_BOT_MAX_CONTENT = 1_500
_SHELL_MAX_CONTENT = 250
_SHELL_MIN_BODY = 20_000
_LANGUAGE_HEADER = re.compile(r"\d+ languages?", re.I)
_LANGUAGE_RUN = 10
_LANGUAGE_LINE = 30
_IGNORED = {"script", "style", "noscript", "template", "nav", "footer", "aside", "svg"}
_BLOCKS = {
    "article", "blockquote", "br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "main", "p",
    "section", "table", "td", "th", "tr",
}


class PageArguments(ToolArguments):
    url: str = Field(min_length=8, max_length=2048, description="Public HTTP(S) URL from the user or a web search result.")


@dataclass(frozen=True)
class Destination:
    scheme: str
    host: str
    port: int
    target: str
    url: str


def _destination(url: str) -> Destination:
    try:
        if len(url) > 2_048 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c == "\\" for c in url):
            raise ValueError
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        port = {"http": 80, "https": 443}[scheme]
        if not parsed.hostname or parsed.username is not None or parsed.port not in (None, port):
            raise ValueError
        host = parsed.hostname.rstrip(".").encode("idna").decode("ascii")
        try:
            ip_address(host)
        except ValueError:
            if not _HOST.fullmatch(host):
                raise ValueError from None
        if "%" in host:
            raise ValueError
    except (KeyError, UnicodeError, ValueError):
        raise ToolError("invalid_page_url", "Use a public HTTP or HTTPS page with a standard port.") from None

    path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parsed.query, safe="=&/?%:@!$'()*+,;[]-._~")
    target = f"{path}?{query}" if query else path
    authority = f"[{host}]" if ":" in host else host
    final_url = urlunsplit((scheme, authority, path, query, ""))
    return Destination(scheme, host, port, target, final_url)


def _public(address: str) -> bool:
    parsed = ip_address(address)
    if parsed.version == 6:
        # Only connect to native global IPv6 addresses.
        if parsed.ipv4_mapped is not None or parsed.sixtofour is not None or parsed.teredo is not None:
            return False
        if parsed not in _GLOBAL_IPV6:
            return False
    return parsed.is_global and not parsed.is_multicast and not parsed.is_reserved


def _connect(destination: Destination, deadline: float):
    records = socket.getaddrinfo(destination.host, destination.port, type=socket.SOCK_STREAM)
    if not records or any(not _public(record[4][0]) for record in records):
        raise ToolError("page_address_blocked", "This URL resolves to a blocked network address.")
    last_error = None
    for family, kind, protocol, _, address in records:
        timeout = _remaining(deadline)
        connection = socket.socket(family, kind, protocol)
        try:
            connection.settimeout(timeout)
            # Connect to the address checked above. HTTPS uses the hostname for TLS.
            connection.connect(address)
            return connection
        except OSError as exc:
            last_error = exc
            connection.close()
    raise last_error


class _PageHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignored = []
        self.title = []
        self.metadata = []
        self.body = []
        self.main = []
        self.in_title = False
        self.in_main = 0

    def _add(self, text: str) -> None:
        self.body.append(text)
        if self.in_main:
            self.main.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in _IGNORED:
            self.ignored.append(tag)
        if self.ignored:
            return
        if tag == "title":
            self.in_title = True
        if tag in {"main", "article"}:
            self.in_main += 1
        if tag in _BLOCKS:
            self._add("\n")
        if tag == "meta":
            attrs = dict(attrs)
            if (attrs.get("name") or attrs.get("property")) in {"description", "og:description"}:
                value = attrs.get("content")
                if value and value not in self.metadata:
                    self.metadata.append(value)

    def handle_endtag(self, tag):
        if self.ignored:
            if tag in self.ignored:
                index = len(self.ignored) - 1 - self.ignored[::-1].index(tag)
                del self.ignored[index:]
            return
        if tag == "title":
            self.in_title = False
        if tag in _BLOCKS:
            self._add("\n")
        if tag in {"main", "article"} and self.in_main:
            self.in_main -= 1

    def handle_data(self, data):
        if not self.ignored:
            if self.in_title:
                self.title.append(data)
            else:
                self._add(data)


def _clean(text: str) -> str:
    return "\n".join(line for raw in text.splitlines() if (line := " ".join(raw.split())))


def _extract(body: bytes, media_type: str, charset: str | None) -> tuple[str, str]:
    try:
        text = body.decode(charset or "utf-8", errors="replace")
    except (LookupError, ValueError):
        text = body.decode("utf-8", errors="replace")
    if media_type == "text/plain":
        return "", _clean(text)
    parser = _PageHTML()
    parser.feed(text)
    parser.close()
    primary = _clean("".join(parser.main)) or _clean("".join(parser.body))
    metadata = "\n".join(parser.metadata)
    return _clean(" ".join(parser.title)), _clean("\n".join((metadata, primary)))


def _strip_language_list(content: str) -> str:
    lines = content.split("\n")
    for index, line in enumerate(lines):
        if not _LANGUAGE_HEADER.fullmatch(line):
            continue
        end = index + 1
        while end < len(lines) and len(lines[end]) <= _LANGUAGE_LINE and not re.search(r"[.!?;:]", lines[end]):
            end += 1
        if end - index - 1 >= _LANGUAGE_RUN:
            return "\n".join(lines[:index] + lines[end:])
    return content


def _blocked(title: str, content: str, body_size: int) -> bool:
    if len(content) <= _BOT_MAX_CONTENT:
        haystack = f"{title}\n{content}".lower()
        if any(phrase in haystack for phrase in _BOT_PHRASES):
            return True
    return len(content) < _SHELL_MAX_CONTENT and body_size >= _SHELL_MIN_BODY


def _remaining(deadline: float) -> float:
    timeout = deadline - monotonic()
    if timeout <= 0:
        raise TimeoutError
    return timeout


def _read(response, deadline: float) -> bytes:
    data = bytearray()
    while len(data) <= MAX_BYTES:
        _remaining(deadline)
        chunk = response.read1(min(64 * 1024, MAX_BYTES + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    if len(data) > MAX_BYTES:
        raise ToolError("page_too_large", "The page exceeds the web reader’s download limit.")
    return bytes(data)


def _fetch(url: str) -> dict:
    deadline = monotonic() + FETCH_TIMEOUT
    visited = set()
    for _ in range(MAX_REDIRECTS + 1):
        destination = _destination(url)
        if destination.url in visited:
            break
        visited.add(destination.url)
        connection_type = HTTPSConnection if destination.scheme == "https" else HTTPConnection
        connection = connection_type(destination.host, destination.port, timeout=_remaining(deadline))

        def connect(*_args, **_kwargs):
            return _connect(destination, deadline)

        connection._create_connection = connect
        cutoff = None
        try:
            connection.request("GET", destination.target, headers={
                "Accept": "text/html,application/xhtml+xml,text/plain",
                "Accept-Encoding": "identity",
                "User-Agent": "EAG-Agent/0.1 (public page reader)",
            })
            peer = connection.sock

            def stop_reading():
                with suppress(OSError):
                    peer.shutdown(socket.SHUT_RDWR)

            cutoff = Timer(_remaining(deadline), stop_reading)
            cutoff.daemon = True
            cutoff.start()
            with connection.getresponse() as response:
                if response.status in _REDIRECT_STATUSES:
                    location = response.headers.get("Location")
                    if not location:
                        raise ToolError("page_redirect_error", "The page redirect omitted a destination.")
                    try:
                        url = urljoin(destination.url, location)
                    except ValueError:
                        raise ToolError("page_redirect_error", "The page returned an invalid redirect URL.") from None
                    continue
                if not 200 <= response.status < 300:
                    raise ToolError("page_http_error", f"The site returned HTTP {response.status}. Try another public source.")
                if response.status == 204:
                    raise ToolError("page_empty", "The page supplied no readable text. Try another public source.")
                media_type = response.headers.get_content_type()
                if not response.headers.get("Content-Type") or media_type not in {
                    "text/html", "application/xhtml+xml", "text/plain",
                }:
                    raise ToolError("page_unsupported_type", "The web reader accepts HTML and plain text.")
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise ToolError("page_unsupported_encoding", "The page uses an unsupported transfer encoding.")
                charset = response.headers.get_content_charset()
                body = _read(response, deadline)
                _remaining(deadline)
        except (OSError, HTTPException):
            _remaining(deadline)
            raise
        finally:
            if cutoff is not None:
                cutoff.cancel()
            connection.close()
        title, content = _extract(body, media_type, charset)
        if not content:
            raise ToolError("page_empty", "The page supplied no readable text. Try another public source.")
        content = _strip_language_list(content)
        if _blocked(title, content, len(body)):
            raise ToolError(
                "page_blocked",
                "The page returned a bot check or no readable content (it may need JavaScript). Try a different source.",
            )
        return {"url": destination.url, "title": title[:200], "content": content[:MAX_CONTENT],
                "truncated": len(content) > MAX_CONTENT}
    raise ToolError("page_redirect_error", "The page redirected too many times. Try another public source.")


def read_web_page(*, url: str) -> dict:
    try:
        return _fetch(url)
    except TimeoutError:
        raise ToolError("page_timeout", "Reading this web page timed out. Try another public source.") from None
    except (OSError, HTTPException):
        raise ToolError("page_unavailable", "The public page could not be opened. Try another source.") from None


WEB_PAGE = Tool(
    name="read_web_page",
    description="Read public text at a URL supplied by the user or returned by web_search. Use this when "
    "a snippet lacks the exact fact, value, or timestamp. Cite the returned final URL when using the page.",
    arguments=PageArguments,
    handler=read_web_page,
)
