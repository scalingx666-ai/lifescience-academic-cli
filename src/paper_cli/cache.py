"""Tiny on-disk JSON cache.

Keys are stable hashes of (url, accept). Only small 2xx text bodies are cached.
Writes are atomic; corrupt entries are treated as misses. No locking: agents may
race, but the worst case is a duplicate fetch, never a corrupted read.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config


def ttl_for(url: str) -> int:
    if "/search" in url or "esearch" in url:
        return 600
    if "fullTextXML" in url or "efetch" in url:
        return 7 * 24 * 3600
    if "citations" in url or "references" in url:
        return 6 * 3600
    if "health" in url:
        return 60
    return 24 * 3600


@dataclass
class CacheEntry:
    body: str
    content_type: str
    fetched_at: float
    status: int


class Cache:
    def __init__(self, cfg: Config, *, enabled: bool | None = None) -> None:
        self.cfg = cfg
        self.enabled = cfg.cache_enabled if enabled is None else enabled
        self.root = Path(cfg.cache_dir)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / key[2:] / "entry.json"

    @staticmethod
    def key(url: str, accept: str) -> str:
        return hashlib.sha256(f"GET\n{url}\n{accept}".encode("utf-8")).hexdigest()

    def get(self, url: str, accept: str, *, ttl: int | None = None) -> CacheEntry | None:
        if not self.enabled:
            return None
        key = self.key(url, accept)
        path = self._path(key)
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return None
        if data.get("v") != 1 or data.get("url") != url:
            return None
        age = time.time() - float(data.get("fetched_at", 0))
        if age > (ttl if ttl is not None else ttl_for(url)):
            return None
        return CacheEntry(
            body=str(data.get("body", "")),
            content_type=str(data.get("content_type", "")),
            fetched_at=float(data.get("fetched_at", 0)),
            status=int(data.get("status", 200)),
        )

    def set(self, url: str, accept: str, body: str, content_type: str, status: int) -> None:
        if not self.enabled or status != 200 or len(body.encode("utf-8", "ignore")) > 5 * 1024 * 1024:
            return
        key = self.key(url, accept)
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"v": 1, "url": url, "fetched_at": time.time(),
                           "status": status, "content_type": content_type,
                           "body": body}, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            return

    def stats(self) -> dict[str, Any]:
        entries = 0
        total = 0
        oldest = None
        newest = None
        if self.root.exists():
            for path in self.root.rglob("entry.json"):
                try:
                    stat = path.stat()
                except OSError:
                    continue
                entries += 1
                total += stat.st_size
                oldest = stat.st_mtime if oldest is None else min(oldest, stat.st_mtime)
                newest = stat.st_mtime if newest is None else max(newest, stat.st_mtime)
        return {
            "dir": str(self.root),
            "enabled": self.enabled,
            "entries": entries,
            "bytes": total,
            "oldest": oldest,
            "newest": newest,
        }

    def clear(self) -> int:
        removed = 0
        if not self.root.exists():
            return 0
        for path in sorted(self.root.rglob("entry.json"), reverse=True):
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        for path in sorted(self.root.rglob("*"), reverse=True):
            if path.is_dir():
                try:
                    path.rmdir()
                except OSError:
                    pass
        return removed
