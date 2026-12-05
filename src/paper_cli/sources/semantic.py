"""Semantic Scholar Graph API (optional; degrades on anonymous rate limits)."""

from __future__ import annotations

import time
from typing import Any

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient
from ..ids import Identifier
from ..models import Filters, Paper, SourceResult
from ..textutil import clean_text

BASE = "https://api.semanticscholar.org/graph/v1"
FIELDS = ",".join([
    "paperId", "externalIds", "title", "abstract", "venue", "year",
    "publicationDate", "authors", "citationCount", "referenceCount",
    "openAccessPdf", "publicationTypes", "journal", "fieldsOfStudy", "tldr",
])


def _headers(cfg: Config) -> dict[str, str]:
    return {"x-api-key": cfg.s2_api_key} if cfg.s2_api_key else {}


def _paper_key(identifier: Identifier) -> str | None:
    if identifier.kind == "doi":
        return f"DOI:{identifier.value}"
    if identifier.kind == "pmid":
        return f"PMID:{identifier.value}"
    if identifier.kind == "pmcid":
        return f"PMCID:{identifier.value}"
    if identifier.kind == "arxiv":
        return f"ARXIV:{identifier.value}"
    if identifier.kind == "semantic":
        return identifier.value
    return None


def parse_item(item: dict) -> Paper | None:
    if not isinstance(item, dict):
        return None
    title = clean_text(item.get("title") or "")
    if not title:
        return None
    ext = item.get("externalIds") or {}
    ids = {
        "doi": str(ext.get("DOI") or "").lower(),
        "pmid": str(ext.get("PubMed") or ""),
        "pmcid": str(ext.get("PubMedCentral") or "").upper(),
        "arxiv": str(ext.get("ArXiv") or ""),
        "semantic": str(item.get("paperId") or ""),
    }
    journal = item.get("journal") or {}
    venue = clean_text(journal.get("name") or item.get("venue") or "")
    types = [str(t).casefold() for t in (item.get("publicationTypes") or [])]
    type_map = {"review": "review", "journalarticle": "article", "preprint": "preprint",
                "conference": "conference", "clinicaltrial": "clinical-trial"}
    ptype = next((type_map[t] for t in types if t in type_map), "article")
    pdf = (item.get("openAccessPdf") or {}).get("url") or ""
    tldr = (item.get("tldr") or {}).get("text") or ""
    return Paper(
        ids=ids,
        title=title,
        authors=[clean_text((a or {}).get("name", "")) for a in (item.get("authors") or [])],
        abstract=clean_text(item.get("abstract") or ""),
        journal=venue,
        year=item.get("year"),
        date=str(item.get("publicationDate") or ""),
        type=ptype,
        url=f"https://www.semanticscholar.org/paper/{item.get('paperId')}" if item.get("paperId") else "",
        pdf_url=pdf,
        oa=bool(pdf) if pdf else None,
        citations=item.get("citationCount"),
        references_count=item.get("referenceCount"),
        source=["semantic"],
        extra={"fields_of_study": item.get("fieldsOfStudy") or [], "tldr": clean_text(tldr),
               "venue": venue},
    )


def search(query: str, filters: Filters, http: HttpClient, cfg: Config) -> SourceResult:
    started = time.monotonic()
    params: dict[str, Any] = {
        "query": query,
        "limit": min(100, filters.limit),
        "offset": filters.offset,
        "fields": FIELDS,
    }
    if filters.year_from or filters.year_to:
        params["year"] = f"{filters.year_from or ''}-{filters.year_to or ''}"
    try:
        data = http.get_json(f"{BASE}/paper/search", params=params,
                             headers=_headers(cfg), source="semantic")
        papers = [p for p in (parse_item(x) for x in data.get("data", []) or []) if p is not None]
        return SourceResult("semantic", papers, data.get("total"), "ok" if papers else "empty",
                            elapsed_ms=int((time.monotonic() - started) * 1000))
    except PaperError as exc:
        return SourceResult("semantic", [], None,
                            "rate_limit" if exc.type == "rate_limit" else "error",
                            error=exc.message,
                            elapsed_ms=int((time.monotonic() - started) * 1000),
                            note="Anonymous Semantic Scholar is frequently rate limited; set SEMANTIC_SCHOLAR_API_KEY.")


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    key = _paper_key(identifier)
    if not key:
        return None
    try:
        data = http.get_json(f"{BASE}/paper/{key}", params={"fields": FIELDS},
                             headers=_headers(cfg), source="semantic")
    except PaperError as exc:
        if exc.type == "not_found":
            return None
        raise
    return parse_item(data)


def _relation(paper: Paper, kind: str, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    paper_id = paper.ids.get("semantic", "")
    if not paper_id:
        return []
    data = http.get_json(f"{BASE}/paper/{paper_id}/{kind}",
                         params={"fields": FIELDS, "limit": min(100, limit)},
                         headers=_headers(cfg), source="semantic")
    key = "citingPaper" if kind == "citations" else "citedPaper"
    return [p for p in (parse_item((row or {}).get(key) or {}) for row in data.get("data", []))
            if p is not None]


def citations(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    return _relation(paper, "citations", limit, http, cfg)


def references(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    return _relation(paper, "references", limit, http, cfg)


def similar(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    paper_id = paper.ids.get("semantic", "")
    if not paper_id:
        return []
    data = http.get_json(f"{BASE}/paper/{paper_id}/recommendations",
                         params={"fields": FIELDS, "limit": min(100, limit)},
                         headers=_headers(cfg), source="semantic")
    return [p for p in (parse_item(x) for x in data.get("data", [])) if p is not None]
