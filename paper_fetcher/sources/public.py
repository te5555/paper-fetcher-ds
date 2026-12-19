"""Download a single public article without browser, proxy or netrc credentials."""

import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests


@dataclass
class Document:
    url: str
    html: str = ""
    pdf: bytes = b""


class AccessError(Exception):
    """A stable reason for the caller, without disclosing response bodies."""


def _check_url(url: str, proxy_host: str, blocked_domains: tuple[str, ...] = ()) -> None:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").rstrip(".")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if (parsed.scheme not in {"http", "https"} or not host or parsed.username is not None
                or port not in (80, 443) or "\\" in parsed.netloc):
            raise AccessError("blocked_url")
        for proxy in (proxy_host, "eproxy.lib.hku.hk", *blocked_domains):
            if proxy and (host == proxy or host.endswith("." + proxy)):
                raise AccessError("blocked_url")
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise AccessError("blocked_url")
    except ValueError as exc:
        raise AccessError("blocked_url") from exc


def download(url: str, proxy_host: str, *, blocked_domains: tuple[str, ...] = ()) -> Document:
    """Retry one interrupted public transfer, never an HTTP refusal or TLS error."""
    try:
        try:
            return _download(url, proxy_host, blocked_domains)
        except requests.exceptions.SSLError:
            raise
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError):
            time.sleep(2)
            return _download(url, proxy_host, blocked_domains)
    except (OSError, requests.RequestException, LookupError, ValueError) as exc:
        raise AccessError("network_error") from exc


def _download(url: str, proxy_host: str, blocked_domains: tuple[str, ...]) -> Document:
    """Check each redirect and limit decompressed response size."""
    with requests.Session() as session:
        session.trust_env = False
        session.headers["User-Agent"] = "paper-fetcher/0.1"
        for _ in range(6):
            _check_url(url, proxy_host, blocked_domains)
            with session.get(url, stream=True, timeout=(8, 25), allow_redirects=False) as resp:
                if resp.is_redirect:
                    url = urljoin(resp.url, resp.headers["Location"])
                    continue
                if resp.status_code in (401, 403, 451):
                    raise AccessError("access_denied")
                if resp.status_code == 429:
                    raise AccessError("rate_limited")
                if resp.status_code in (404, 410):
                    raise AccessError("not_found")
                resp.raise_for_status()
                if resp.status_code != 200:
                    raise AccessError("incomplete_response")
                kind = resp.headers.get("content-type", "").lower()
                limit = 12 * 1024 * 1024 if "html" in kind else 64 * 1024 * 1024
                data = bytearray()
                for chunk in resp.iter_content(64 * 1024):
                    if len(data) + len(chunk) > limit:
                        raise AccessError("too_large")
                    data.extend(chunk)
                if data.lstrip().startswith(b"%PDF-"):
                    return Document(resp.url, pdf=bytes(data))
                if "html" in kind:
                    encoding = resp.encoding if "charset" in kind else "utf-8"
                    return Document(resp.url, html=data.decode(encoding or "utf-8", "replace"))
                raise AccessError("unsupported_content")
        raise AccessError("too_many_redirects")
