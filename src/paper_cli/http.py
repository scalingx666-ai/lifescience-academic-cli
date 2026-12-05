"""HTTP layer: retries, pacing, cache, and a DNS-over-HTTPS escape hatch.

Some networks resolve blocked hosts to 198.18.0.0/15 (a fake-IP range) and then
fail the TLS handshake. ``PAPER_CLI_DOH=auto`` detects that and re-resolves the
affected host through AliDNS/Cloudflare DoH, substituting only that host in
``socket.getaddrinfo``. TLS SNI stays the original hostname.
"""

from __future__ import annotations

import email.utils
import http.client
import ipaddress
import json
import os
import random
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from . import __version__
from .cache import Cache
from .config import Config
from .errors import PaperError, network, not_found, rate_limit, upstream, config_error
from .ratelimit import LIMITER

FAKE_NET = ipaddress.ip_network("198.18.0.0/15")
DOH_PROVIDERS = (
    ("https://223.5.5.5/resolve", "alidns"),
    ("https://1.1.1.1/dns-query", "cloudflare"),
)
_DOH_CACHE: dict[str, tuple[str, float]] = {}
_SYSTEM_CACHE: dict[str, tuple[list[str], float]] = {}
_NEEDS_DOH: set[str] = set()
_DOH_INSTALLED = False
_ORIG_GETADDRINFO = socket.getaddrinfo
_SSL_CONTEXT = ssl.create_default_context()


def _host_is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _system_ips(host: str) -> list[str]:
    now = time.time()
    cached = _SYSTEM_CACHE.get(host)
    if cached and now - cached[1] < 600:
        return cached[0]
    ips: list[str] = []
    try:
        for info in _ORIG_GETADDRINFO(host, 443, socket.AF_UNSPEC, socket.SOCK_STREAM):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    _SYSTEM_CACHE[host] = (ips, now)
    return ips


def _doh_lookup(host: str) -> str | None:
    now = time.time()
    cached = _DOH_CACHE.get(host)
    if cached and now - cached[1] < 600:
        return cached[0]
    for base, kind in DOH_PROVIDERS:
        url = f"{base}?name={urllib.parse.quote(host)}&type=A"
        headers = {"Accept": "application/dns-json"}
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=6, context=_SSL_CONTEXT) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            answers = data.get("Answer") or []
            for ans in answers:
                if int(ans.get("type", 0)) == 1 and ans.get("data"):
                    ip = str(ans["data"])
                    _DOH_CACHE[host] = (ip, now)
                    return ip
        except Exception:
            continue
    return None


def _needs_doh(host: str) -> bool:
    if host in _NEEDS_DOH:
        return True
    for ip in _system_ips(host):
        try:
            if ipaddress.ip_address(ip) in FAKE_NET:
                _NEEDS_DOH.add(host)
                return True
        except ValueError:
            continue
    return False


def install_doh(mode: str) -> None:
    """Install the getaddrinfo patch once. ``off`` leaves the process untouched."""
    global _DOH_INSTALLED
    if _DOH_INSTALLED or mode == "off":
        return
    _DOH_INSTALLED = True
    force = mode == "on"

    def patched(host, port, family=0, type=0, proto=0, flags=0):  # type: ignore[no-untyped-def]
        if isinstance(host, str) and not _host_is_ip(host) and not host.endswith(".local"):
            if force or _needs_doh(host):
                ip = _doh_lookup(host)
                if ip:
                    return _ORIG_GETADDRINFO(ip, port, socket.AF_INET, type or socket.SOCK_STREAM, proto)
        return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)

    socket.getaddrinfo = patched  # type: ignore[assignment]


@dataclass
class HttpResponse:
    status: int
    url: str
    headers: dict[str, str]
    body: bytes
    from_cache: bool = False
    elapsed_ms: int = 0

    @property
    def text(self) -> str:
        ctype = self.headers.get("content-type", "")
        charset = "utf-8"
        for part in ctype.split(";"):
            part = part.strip()
            if part.lower().startswith("charset="):
                charset = part.split("=", 1)[1].strip().strip('"')
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise upstream(f"Expected JSON from {self.url}, got {self.headers.get('content-type', 'unknown')}",
                           hint="Retry with --no-cache; if it persists the upstream schema changed.") from exc


def _retry_after(headers: dict[str, str]) -> float | None:
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            dt = email.utils.parsedate_to_datetime(raw)
            return max(0.0, dt.timestamp() - time.time())
        except (TypeError, ValueError):
            return None


def _error_for_status(status: int, url: str, headers: dict[str, str], body: bytes,
                      source: str | None) -> PaperError:
    snippet = body.decode("utf-8", "replace").strip().replace("\n", " ")[:300]
    if status == 404:
        return not_found(f"Upstream returned 404 for {url}", source=source,
                         hint="Check the identifier; the record may not exist in this source.")
    if status in (401, 403):
        return config_error(
            f"Upstream returned {status} for {url}",
            hint="Set the source API key (e.g. SEMANTIC_SCHOLAR_API_KEY) or retry later.",
        )
    if status == 429:
        return rate_limit(f"Upstream returned 429 for {url}", source=source,
                          retry_after=_retry_after(headers),
                          hint="Wait for retry_after_seconds, lower concurrency, or configure an API key.")
    if status >= 500:
        return PaperError("upstream", f"Upstream returned {status} for {url}",
                          subtype="server_error", source=source, code=status,
                          retryable=True, hint="Retry later; the source is degraded.")
    return PaperError("upstream", f"Upstream returned {status} for {url}: {snippet}",
                      subtype="http_error", source=source, code=status,
                      hint="Inspect the identifier/query; use --verbose for the request.")


class HttpClient:
    def __init__(self, cfg: Config, *, verbose: bool = False, quiet: bool = False) -> None:
        self.cfg = cfg
        self.verbose = verbose
        self.quiet = quiet
        self.cache = Cache(cfg)
        install_doh(cfg.doh)

    def log(self, message: str) -> None:
        if self.verbose and not self.quiet:
            print(f"[paper] {message}", file=sys.stderr)

    def _opener(self) -> urllib.request.OpenerDirector:
        handlers: list[urllib.request.BaseHandler] = [
            urllib.request.HTTPSHandler(context=_SSL_CONTEXT),
            urllib.request.HTTPRedirectHandler(),
        ]
        return urllib.request.build_opener(*handlers)

    def request(self, url: str, *, params: dict[str, Any] | None = None,
                headers: dict[str, str] | None = None, accept: str = "application/json",
                timeout: float | None = None, retries: int | None = None,
                cache_ttl: int | None = None, binary: bool = False,
                max_bytes: int = 60 * 1024 * 1024, method: str = "GET",
                data: bytes | None = None, source: str | None = None) -> HttpResponse:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https"):
            raise PaperError("validation", f"Only http(s) URLs are allowed: {url}",
                             subtype="invalid_url", param="url")
        if params:
            query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None},
                                           doseq=True)
            url = url + ("&" if parsed.query else "?") + query

        req_headers = {
            "User-Agent": self.cfg.user_agent(),
            "Accept": accept,
        }
        if headers:
            req_headers.update(headers)

        cache_url = url
        if not binary and method == "GET":
            cached = self.cache.get(cache_url, accept, ttl=cache_ttl)
            if cached is not None:
                self.log(f"cache hit {url}")
                return HttpResponse(cached.status, url, {"content-type": cached.content_type},
                                    cached.body.encode("utf-8"), from_cache=True, elapsed_ms=0)

        attempts = (self.cfg.retries if retries is None else retries) + 1
        host_cap = 8.0 if parsed.hostname == "www.ebi.ac.uk" else None
        if host_cap and retries is None:
            attempts = 1
        timeout = timeout or (min(self.cfg.timeout, host_cap) if host_cap else self.cfg.timeout)
        last_error: PaperError | None = None
        tried_doh = False

        for attempt in range(attempts):
            LIMITER.wait(parsed.hostname or "")
            started = time.monotonic()
            try:
                req = urllib.request.Request(url, headers=req_headers, method=method, data=data)
                self.log(f"{method} {url}")
                with self._opener().open(req, timeout=timeout) as resp:
                    body = resp.read(max_bytes + 1)
                    if len(body) > max_bytes:
                        raise PaperError("validation", f"Response exceeds {max_bytes} bytes",
                                         subtype="response_too_large", param="max_bytes")
                    final_url = resp.geturl()
                    if urllib.parse.urlsplit(final_url).scheme not in ("http", "https"):
                        raise PaperError("validation", "Redirected to a non-http(s) URL",
                                         subtype="unsafe_redirect")
                    resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                    elapsed = int((time.monotonic() - started) * 1000)
                    if not binary and method == "GET" and resp.status == 200:
                        self.cache.set(cache_url, accept, body.decode("utf-8", "replace"),
                                       resp_headers.get("content-type", ""), resp.status)
                    return HttpResponse(resp.status, final_url, resp_headers, body,
                                        from_cache=False, elapsed_ms=elapsed)
            except urllib.error.HTTPError as exc:
                resp_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
                body = b""
                try:
                    body = exc.read(200_000)
                except Exception:
                    pass
                err = _error_for_status(exc.code, url, resp_headers, body, source)
                last_error = err
                self.log(f"HTTP {exc.code} ({attempt + 1}/{attempts})")
                if exc.code not in (408, 429, 500, 501, 502, 503, 504) or attempt == attempts - 1:
                    raise err
            except (urllib.error.URLError, ssl.SSLError, TimeoutError, socket.timeout,
                    ConnectionError, http.client.HTTPException, OSError) as exc:
                reason = getattr(exc, "reason", exc)
                self.log(f"transport error ({attempt + 1}/{attempts}): {reason}")
                host = parsed.hostname or ""
                if not tried_doh and self.cfg.doh != "off" and not _host_is_ip(host):
                    tried_doh = True
                    _NEEDS_DOH.add(host)
                    if _doh_lookup(host):
                        continue
                last_error = network(f"Request failed: {reason}", source=source,
                                     hint="Check connectivity/proxy; retry with PAPER_CLI_DOH=on if DNS is tampered.")
                if attempt == attempts - 1:
                    raise last_error
            if attempt < attempts - 1:
                delay = min(8.0, 0.6 * (2 ** attempt)) + random.uniform(0, 0.4)
                if last_error and last_error.retry_after_seconds:
                    delay = max(delay, last_error.retry_after_seconds)
                self.log(f"retrying in {delay:.1f}s")
                time.sleep(delay)

        raise last_error or network("Request failed", source=source)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self.request(url, **kwargs).json()

    def download(self, url: str, dest: str | os.PathLike[str], *,
                 max_bytes: int = 50 * 1024 * 1024, timeout: float | None = None,
                 source: str | None = None) -> dict[str, Any]:
        import hashlib
        import tempfile
        from pathlib import Path

        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https"):
            raise PaperError("validation", f"Refusing non-http(s) download: {url}",
                             subtype="invalid_url", param="url")
        resp = self.request(url, accept="application/pdf,*/*", binary=True,
                            max_bytes=max_bytes, timeout=timeout, source=source)
        path = Path(dest).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".part", dir=str(path.parent))
        digest = hashlib.sha256()
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(resp.body)
                digest.update(resp.body)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return {
            "path": str(path),
            "bytes": len(resp.body),
            "sha256": digest.hexdigest(),
            "url": resp.url,
            "status": resp.status,
        }
