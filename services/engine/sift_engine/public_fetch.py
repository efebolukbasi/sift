"""Bounded HTTPS GET, with a single public DNS resolution pinned to the TLS peer."""

import http.client
import ipaddress
import re
import socket
import ssl
import time
import threading
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

from sift_engine.responses import SECRET

MAX_BYTES = 6 * 1024 * 1024
DEADLINE = 24
PRIVATE_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".test",
    ".invalid",
    ".onion",
    ".home.arpa",
)
SENSITIVE = re.compile(
    r"(?i)(?:key|token|secret|signature|credential|password|authorization|session|^sig$|^code$|^x-amz-|^x-goog-)"
)


class SourceError(ValueError):
    pass


def public_url(value):
    if not isinstance(value, str) or not value.isascii() or not 8 < len(value) < 2048:
        raise SourceError("Supply a short public HTTPS URL.")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        raise SourceError("Invalid public URL.") from None
    if (
        parsed.scheme != "https"
        or port not in (443, None)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or host.endswith(PRIVATE_SUFFIXES)
        or len(host) > 253
        or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*", host)
        or any(
            p.startswith("-") or p.endswith("-") or len(p) > 63 for p in host.split(".")
        )
    ):
        raise SourceError(
            "Use a public HTTPS hostname without credentials or fragments."
        )
    decoded = unquote(value)
    if (
        any(ord(c) < 32 or ord(c) == 127 for c in decoded)
        or "\\" in decoded
        or " " in value
    ):
        raise SourceError("Invalid public URL characters.")
    if SECRET.search(decoded) or any(
        SENSITIVE.search(k) for k, _ in parse_qsl(parsed.query, keep_blank_values=True)
    ):
        raise SourceError("Credential-bearing URLs cannot be imported.")
    return urlunsplit(("https", host, parsed.path or "/", parsed.query, ""))


def public_ip(value):
    ip = ipaddress.ip_address(value)
    return ip.is_global and not (
        ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or getattr(ip, "ipv4_mapped", None)
        or getattr(ip, "sixtofour", None)
        or getattr(ip, "teredo", None)
        or (ip.version == 6 and ip in ipaddress.ip_network("64:ff9b::/96"))
    )


@dataclass(frozen=True)
class Payload:
    body: bytes
    mime: str


_arxiv_lock = threading.Lock()
_arxiv_last = 0.0


def get_public(value):
    global _arxiv_last
    url = public_url(value)
    if urlsplit(url).hostname == "export.arxiv.org":
        with _arxiv_lock:
            time.sleep(max(0.0, 3.1 - (time.monotonic() - _arxiv_last)))
            try:
                return _get_public(url)
            finally:
                _arxiv_last = time.monotonic()
    return _get_public(url)


def _connect_public(host, end):
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if exc.errno == socket.EAI_NONAME:
            raise SourceError("The approved hostname has no DNS address.") from None
        raise SourceError("Could not resolve the approved hostname.") from None
    if not addresses or any(not public_ip(a[4][0]) for a in addresses):
        raise SourceError("Destination has a nonpublic network address.")
    context = ssl.create_default_context()
    sock = None
    for family, socktype, proto, _, addr in addresses[:6]:
        try:
            with socket.socket(family, socktype, proto) as raw:
                raw.settimeout(max(0.1, min(4.0, end - time.monotonic())))
                raw.connect(addr)
                sock = context.wrap_socket(raw, server_hostname=host)
            break
        except (OSError, ssl.SSLError):
            if time.monotonic() > end:
                break
    if sock is None:
        raise SourceError("Could not connect to the approved HTTPS destination.")
    return sock


def _get_public(value):
    url = public_url(value)
    parsed = urlsplit(url)
    host = parsed.hostname
    end = time.monotonic() + DEADLINE
    try:
        sock = _connect_public(host, end)
        conn = http.client.HTTPSConnection(host, 443)
        conn.sock = sock  # HTTPConnection uses this TLS socket; no second name lookup.
        try:
            sock.settimeout(max(0.1, end - time.monotonic()))
            target = parsed.path + (("?" + parsed.query) if parsed.query else "")
            conn.request(
                "GET",
                target,
                headers={
                    "User-Agent": "Sift-Research/1.0",
                    "Accept-Encoding": "identity",
                    "Accept": "*/*",
                },
            )
            response = conn.getresponse()
            if 300 <= response.status < 400:
                raise SourceError(
                    "This URL redirects. Register the final public URL for separate approval."
                )
            if response.status != 200:
                raise SourceError(f"Public source returned HTTP {response.status}.")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise SourceError("Compressed network transfers are unsupported.")
            size = response.getheader("Content-Length")
            if size is not None and (not size.isdecimal() or int(size) > MAX_BYTES):
                raise SourceError("Public source exceeds the download limit.")
            data = bytearray()
            while not response.isclosed():
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise SourceError("Public source timed out.")
                sock.settimeout(remaining)
                block = response.read1(min(65536, MAX_BYTES + 1 - len(data)))
                if not block:
                    break
                data.extend(block)
                if len(data) > MAX_BYTES:
                    raise SourceError("Public source exceeds the download limit.")
            if not data or (size is not None and len(data) != int(size)):
                raise SourceError("Incomplete public source response.")
            return Payload(bytes(data), response.headers.get_content_type())
        finally:
            conn.close()
    except TimeoutError:
        raise SourceError("Public source timed out.") from None
    except (OSError, http.client.HTTPException, UnicodeError):
        raise SourceError("Public HTTPS retrieval failed.") from None
