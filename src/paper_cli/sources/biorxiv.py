"""bioRxiv / medRxiv.

There is no search API. Search is a Crossref query restricted to prefix 10.1101
and marked best-effort; lookup by DOI uses the native details endpoint, which
also tells us the server.
"""

from __future__ import annotations

import time
from typing import Any

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient
from ..ids import Identifier
from ..models import Filters, Paper, SourceResult
from ..textutil import clean_text
from . import crossref

DETAILS = "https://api.biorxiv.org/details"


def _server_get(doi: str, server: str, http: HttpClient) -> Paper | None:
    data = http.get_json(f"{DETAILS}/{server}/{doi}", source=server)
    collection = data.get("collection") or []
    if not collection:
        return None
    item = collection[0]
    version = str(item.get("version") or "1")
    authors = [clean_text(a) for a in str(item.get("authors") or "").split(";") if clean_text(a)]
    published = str(item.get("date") or "")
    paper = Paper(
        ids={"doi": str(item.get("doi") or doi).lower()},
        title=clean_text(item.get("title") or ""),
        authors=authors,
        abstract=clean_text(item.get("abstract") or ""),
        journal="bioRxiv" if server == "biorxiv" else "medRxiv",
        year=int(published[:4]) if published[:4].isdigit() else None,
        date=published,
        type="preprint",
        url=f"https://www.{server}.org/content/{doi}v{version}",
        pdf_url=f"https://www.{server}.org/content/{doi}v{version}.full.pdf",
        oa=True,
        oa_status="green",
        license=clean_text(item.get("license") or ""),
        source=[server],
        extra={"category": item.get("category", ""), "version": version,
               "jatsxml": item.get("jatsxml", ""), "published": item.get("published", ""),
               "author_corresponding": item.get("author_corresponding", "")},
    )
    return paper if paper.title else None


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    if identifier.kind != "doi":
        return None
    for server in ("biorxiv", "medrxiv"):
        try:
            paper = _server_get(identifier.value, server, http)
        except PaperError as exc:
            if exc.type in ("not_found", "upstream"):
                continue
            raise
        if paper:
            return paper
    return None


def search(query: str, filters: Filters, http: HttpClient, cfg: Config, *,
           server: str = "biorxiv") -> SourceResult:
    started = time.monotonic()
    params: dict[str, Any] = {
        "query.bibliographic": query,
        "rows": min(100, filters.limit),
        "offset": filters.offset,
        "filter": "prefix:10.1101,type:posted-content",
    }
    if cfg.polite_email:
        params["mailto"] = cfg.polite_email
    if filters.sort == "date":
        params.update({"sort": "published", "order": "desc"})
    try:
        data = http.get_json(crossref.BASE, params=params, source=server)
        message = data.get("message") or {}
        papers = []
        for item in message.get("items", []) or []:
            paper = crossref.parse_item(item)
            if paper is None:
                continue
            paper.source = [server]
            paper.type = "preprint"
            paper.journal = "bioRxiv" if server == "biorxiv" else "medRxiv"
            paper.oa = True
            if paper.ids.get("doi"):
                paper.url = f"https://www.{server}.org/content/{paper.ids['doi']}v1"
            papers.append(paper)
        total = int(message.get("total-results", 0) or 0)
        return SourceResult(server, papers, total, "ok" if papers else "empty",
                            elapsed_ms=int((time.monotonic() - started) * 1000),
                            note="best_effort: Crossref prefix query, not the native server index")
    except PaperError as exc:
        return SourceResult(server, [], None,
                            "rate_limit" if exc.type == "rate_limit" else "error",
                            error=exc.message,
                            elapsed_ms=int((time.monotonic() - started) * 1000))
