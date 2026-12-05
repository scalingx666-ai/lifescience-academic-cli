"""Crossref: DOI metadata, broad search, deposited reference lists."""

from __future__ import annotations

import time
import urllib.parse
from typing import Any

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient
from ..ids import Identifier
from ..models import Filters, Paper, SourceResult
from ..textutil import clean_text

BASE = "https://api.crossref.org/works"
SELECT = ",".join([
    "DOI", "title", "author", "container-title", "issued", "published", "type",
    "is-referenced-by-count", "reference-count", "URL", "link", "license",
    "abstract", "volume", "issue", "page", "publisher", "subject",
])


def _params(cfg: Config) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if cfg.polite_email:
        params["mailto"] = cfg.polite_email
    return params


def _date_parts(value: Any) -> tuple[int | None, str]:
    if not isinstance(value, dict):
        return None, ""
    parts = value.get("date-parts") or []
    if parts and isinstance(parts[0], list) and parts[0]:
        nums = [int(x) for x in parts[0] if str(x).isdigit()]
        if nums:
            year = nums[0]
            month = nums[1] if len(nums) > 1 else None
            day = nums[2] if len(nums) > 2 else None
            if month and day:
                return year, f"{year}-{month:02d}-{day:02d}"
            if month:
                return year, f"{year}-{month:02d}"
            return year, str(year)
    return None, ""


def _authors(item: dict) -> list[str]:
    out = []
    for author in item.get("author") or []:
        if not isinstance(author, dict):
            continue
        given = clean_text(author.get("given") or "")
        family = clean_text(author.get("family") or "")
        name = clean_text(author.get("name") or "")
        if not name:
            name = f"{given} {family}".strip()
        if name:
            out.append(name)
    return out


def parse_item(item: dict) -> Paper | None:
    if not isinstance(item, dict):
        return None
    doi = str(item.get("DOI") or "").lower()
    title_list = item.get("title") or []
    title = clean_text(title_list[0] if isinstance(title_list, list) and title_list else title_list)
    if not title:
        return None
    year, date = _date_parts(item.get("published") or item.get("issued"))
    journal_list = item.get("container-title") or []
    journal = clean_text(journal_list[0] if isinstance(journal_list, list) and journal_list else journal_list)
    raw_type = str(item.get("type") or "")
    type_map = {
        "journal-article": "article",
        "posted-content": "preprint",
        "proceedings-article": "article",
        "book-chapter": "book-chapter",
        "monograph": "book",
        "report": "report",
        "dataset": "dataset",
    }
    pdf_url = ""
    for link in item.get("link") or []:
        if isinstance(link, dict) and "pdf" in str(link.get("content-type", "")).lower():
            pdf_url = str(link.get("URL") or "")
            break
    licenses = item.get("license") or []
    license_url = ""
    if licenses and isinstance(licenses[0], dict):
        license_url = str(licenses[0].get("URL") or "")
    citations = item.get("is-referenced-by-count")
    references_count = item.get("reference-count")
    return Paper(
        ids={"doi": doi},
        title=title,
        authors=_authors(item),
        abstract=clean_text(str(item.get("abstract") or "")),
        journal=journal,
        year=year,
        date=date,
        type=type_map.get(raw_type, raw_type or "article"),
        volume=str(item.get("volume") or ""),
        issue=str(item.get("issue") or ""),
        pages=str(item.get("page") or "").replace("-", "–"),
        url=str(item.get("URL") or (f"https://doi.org/{doi}" if doi else "")),
        pdf_url=pdf_url,
        license=license_url,
        citations=int(citations) if isinstance(citations, int) else None,
        references_count=int(references_count) if isinstance(references_count, int) else None,
        source=["crossref"],
        extra={"publisher": item.get("publisher", ""), "subject": item.get("subject", []),
               "crossref_type": raw_type},
    )


def search(query: str, filters: Filters, http: HttpClient, cfg: Config) -> SourceResult:
    started = time.monotonic()
    params: dict[str, Any] = {
        "query.bibliographic": query,
        "rows": min(100, filters.limit),
        "offset": filters.offset,
    }
    params.update(_params(cfg))
    filters_out = []
    if filters.year_from:
        filters_out.append(f"from-pub-date:{filters.year_from}-01-01")
    if filters.year_to:
        filters_out.append(f"until-pub-date:{filters.year_to}-12-31")
    if filters.type == "preprint":
        filters_out.append("type:posted-content")
    elif filters.type:
        filters_out.append("type:journal-article")
    if filters_out:
        params["filter"] = ",".join(filters_out)
    if filters.sort == "citations":
        params.update({"sort": "is-referenced-by-count", "order": "desc"})
    elif filters.sort == "date":
        params.update({"sort": "published", "order": "desc"})
    try:
        data = http.get_json(BASE, params=params, source="crossref")
        message = data.get("message") or {}
        papers = [p for p in (parse_item(item) for item in message.get("items", []) or []) if p is not None]
        total = int(message.get("total-results", 0) or 0)
        return SourceResult("crossref", papers, total, "ok" if papers else "empty",
                            elapsed_ms=int((time.monotonic() - started) * 1000))
    except PaperError as exc:
        return SourceResult("crossref", [], None,
                            "rate_limit" if exc.type == "rate_limit" else "error",
                            error=exc.message,
                            elapsed_ms=int((time.monotonic() - started) * 1000))


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    if identifier.kind != "doi":
        return None
    doi = urllib.parse.quote(identifier.value, safe="/")
    params = _params(cfg)
    try:
        data = http.get_json(f"{BASE}/{doi}", params=params, source="crossref")
    except PaperError as exc:
        if exc.type == "not_found":
            return None
        raise
    return parse_item(data.get("message") or {})


def references(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    doi = paper.ids.get("doi", "")
    if not doi:
        return []
    params = _params(cfg)
    data = http.get_json(f"{BASE}/{urllib.parse.quote(doi, safe='/')}", params=params,
                         source="crossref")
    refs = (data.get("message") or {}).get("reference") or []
    out: list[Paper] = []
    for ref in refs[:limit]:
        if not isinstance(ref, dict):
            continue
        ref_doi = str(ref.get("DOI") or "").lower()
        title = clean_text(str(ref.get("article-title") or ref.get("volume-title")
                                or ref.get("unstructured") or ""))
        year = ref.get("year")
        out.append(Paper(
            ids={"doi": ref_doi},
            title=title,
            authors=[clean_text(str(ref.get("author") or ""))] if ref.get("author") else [],
            journal=clean_text(str(ref.get("journal-title") or "")),
            year=int(year) if str(year or "").isdigit() else None,
            type="article",
            source=["crossref"],
            extra={"unstructured": clean_text(str(ref.get("unstructured") or "")),
                   "relation": "references"},
        ))
    return out
