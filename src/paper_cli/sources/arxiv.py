"""arXiv Atom API and HTML full text."""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET

from ..config import Config
from ..errors import PaperError, not_found
from ..http import HttpClient
from ..ids import Identifier, arxiv_versionless
from ..models import Filters, Paper, SourceResult
from ..textutil import clean_text

API = "https://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"
FIELD_PREFIX = re.compile(r"(?:^|\s)(ti|au|abs|co|jr|cat|rn|id|all):", re.IGNORECASE)


def _entry_to_paper(entry: ET.Element) -> Paper | None:
    raw_id = clean_text(entry.findtext(f"{ATOM}id"))
    m = re.search(r"abs/(.+?)(?:v\d+)?$", raw_id)
    arxiv_id = m.group(1) if m else raw_id.rsplit("/", 1)[-1]
    title = clean_text(entry.findtext(f"{ATOM}title"))
    if not arxiv_id or not title:
        return None
    authors = [clean_text(a.findtext(f"{ATOM}name")) for a in entry.findall(f"{ATOM}author")]
    published = clean_text(entry.findtext(f"{ATOM}published"))
    updated = clean_text(entry.findtext(f"{ATOM}updated"))
    year = int(published[:4]) if published[:4].isdigit() else None
    doi = clean_text(entry.findtext(f"{ARXIV}doi")).lower()
    journal_ref = clean_text(entry.findtext(f"{ARXIV}journal_ref"))
    comment = clean_text(entry.findtext(f"{ARXIV}comment"))
    categories = [c.attrib.get("term", "") for c in entry.findall(f"{ATOM}category") if c.attrib.get("term")]
    pdf_url = f"https://arxiv.org/pdf/{arxiv_id}"
    for link in entry.findall(f"{ATOM}link"):
        if link.attrib.get("title") == "pdf" and link.attrib.get("href"):
            pdf_url = link.attrib["href"]
    return Paper(
        ids={"arxiv": arxiv_id, "doi": doi},
        title=title,
        authors=[a for a in authors if a],
        abstract=clean_text(entry.findtext(f"{ATOM}summary")),
        journal=journal_ref or "arXiv",
        year=year,
        date=published[:10],
        type="preprint",
        url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=pdf_url,
        oa=True,
        oa_status="green",
        source=["arxiv"],
        extra={"categories": categories, "comment": comment, "updated": updated[:10],
               "primary_category": (entry.find(f"{ARXIV}primary_category").attrib.get("term", "")
                                    if entry.find(f"{ARXIV}primary_category") is not None else "")},
    )


def _parse_feed(body: bytes) -> list[Paper]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        from ..errors import upstream

        raise upstream("arXiv returned malformed Atom XML", source="arxiv") from exc
    return [p for p in (_entry_to_paper(e) for e in root.findall(f"{ATOM}entry")) if p is not None]


def search(query: str, filters: Filters, http: HttpClient, cfg: Config) -> SourceResult:
    started = time.monotonic()
    search_query = query.strip()
    if not FIELD_PREFIX.search(search_query):
        search_query = f"all:{search_query}"
    sort_by = {"date": "submittedDate", "citations": "relevance"}.get(filters.sort, "relevance")
    params = {
        "search_query": search_query,
        "start": filters.offset,
        "max_results": min(200, filters.limit),
        "sortBy": sort_by,
        "sortOrder": "descending",
    }
    try:
        resp = http.request(API, params=params, accept="application/atom+xml", source="arxiv")
        papers = _parse_feed(resp.body)
        total = None
        m = re.search(rb"<opensearch:totalResults[^>]*>(\d+)<", resp.body)
        if m:
            total = int(m.group(1))
        return SourceResult("arxiv", papers, total, "ok" if papers else "empty",
                            elapsed_ms=int((time.monotonic() - started) * 1000))
    except PaperError as exc:
        return SourceResult("arxiv", [], None,
                            "rate_limit" if exc.type == "rate_limit" else "error",
                            error=exc.message,
                            elapsed_ms=int((time.monotonic() - started) * 1000))


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    if identifier.kind != "arxiv":
        return None
    resp = http.request(API, params={"id_list": identifier.value},
                        accept="application/atom+xml", source="arxiv")
    papers = _parse_feed(resp.body)
    return papers[0] if papers else None


def fulltext_html(paper: Paper, http: HttpClient) -> str:
    arxiv_id = arxiv_versionless(paper.ids.get("arxiv", ""))
    if not arxiv_id:
        raise not_found("No arXiv ID on this record", source="arxiv")
    url = f"https://arxiv.org/html/{arxiv_id}"
    try:
        resp = http.request(url, accept="text/html", source="arxiv",
                            cache_ttl=7 * 24 * 3600)
    except PaperError as exc:
        raise not_found("arXiv HTML is not available for this paper", source="arxiv",
                        hint="Try `paper pdf` (arXiv PDF) or `paper fulltext` on the published DOI.") from exc
    return resp.text
