"""OpenAlex: broad metadata, OA links, citations, references, related works."""

from __future__ import annotations

import time
from typing import Any

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient
from ..ids import Identifier
from ..models import Filters, Paper, SourceResult
from ..textutil import clean_text, reconstruct_abstract

BASE = "https://api.openalex.org"
SELECT = ",".join([
    "id", "doi", "title", "display_name", "publication_year", "publication_date",
    "type", "type_crossref", "cited_by_count", "open_access", "primary_location",
    "best_oa_location", "authorships", "ids", "referenced_works",
    "referenced_works_count", "related_works", "abstract_inverted_index",
    "is_retracted", "language", "biblio", "concepts", "relevance_score",
])


def _params(cfg: Config) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if cfg.polite_email:
        params["mailto"] = cfg.polite_email
    if cfg.openalex_api_key:
        params["api_key"] = cfg.openalex_api_key
    return params


def _work_key(identifier: Identifier) -> str | None:
    if identifier.kind == "openalex":
        return identifier.value.upper()
    if identifier.kind == "doi":
        return f"doi:{identifier.value}"
    if identifier.kind == "pmid":
        return f"pmid:{identifier.value}"
    if identifier.kind == "pmcid":
        return f"pmcid:{identifier.value}"
    if identifier.kind == "arxiv":
        return f"doi:10.48550/arxiv.{identifier.value}"
    return None


def _short_id(value: str | None) -> str:
    if not value:
        return ""
    return str(value).rstrip("/").rsplit("/", 1)[-1]


def parse_work(work: dict) -> Paper | None:
    if not isinstance(work, dict):
        return None
    title = clean_text(work.get("title") or work.get("display_name") or "")
    if not title:
        return None
    ids: dict[str, str] = {}
    raw_ids = work.get("ids") or {}
    if raw_ids.get("openalex"):
        ids["openalex"] = _short_id(raw_ids["openalex"]).upper()
    if work.get("id"):
        ids["openalex"] = _short_id(work["id"]).upper()
    if raw_ids.get("doi"):
        ids["doi"] = str(raw_ids["doi"]).replace("https://doi.org/", "").lower()
    elif work.get("doi"):
        ids["doi"] = str(work["doi"]).replace("https://doi.org/", "").lower()
    if raw_ids.get("pmid"):
        ids["pmid"] = "".join(ch for ch in str(raw_ids["pmid"]) if ch.isdigit())
    if raw_ids.get("pmcid"):
        pmcid = _short_id(raw_ids["pmcid"]).upper()
        ids["pmcid"] = pmcid if pmcid.startswith("PMC") else f"PMC{pmcid}"
    authors = []
    for authorship in work.get("authorships") or []:
        author = (authorship or {}).get("author") or {}
        name = clean_text(author.get("display_name") or "")
        if name:
            authors.append(name)
    location = work.get("primary_location") or {}
    source = (location.get("source") or {})
    best = work.get("best_oa_location") or {}
    oa = work.get("open_access") or {}
    biblio = work.get("biblio") or {}
    concepts = [clean_text(c.get("display_name", "")) for c in (work.get("concepts") or [])[:6]
                if isinstance(c, dict)]
    paper = Paper(
        ids=ids,
        title=title,
        authors=authors,
        abstract=reconstruct_abstract(work.get("abstract_inverted_index")),
        journal=clean_text(source.get("display_name") or ""),
        year=work.get("publication_year"),
        date=str(work.get("publication_date") or ""),
        type=clean_text(work.get("type") or work.get("type_crossref") or ""),
        volume=str(biblio.get("volume") or ""),
        issue=str(biblio.get("issue") or ""),
        pages="-".join(x for x in (str(biblio.get("first_page") or ""), str(biblio.get("last_page") or "")) if x),
        url=location.get("landing_page_url") or (f"https://doi.org/{ids['doi']}" if ids.get("doi") else ""),
        pdf_url=best.get("pdf_url") or location.get("pdf_url") or "",
        oa=oa.get("is_oa"),
        oa_status=str(oa.get("oa_status") or ""),
        license=str(best.get("license") or location.get("license") or ""),
        citations=work.get("cited_by_count"),
        references_count=work.get("referenced_works_count"),
        retracted=work.get("is_retracted"),
        source=["openalex"],
        score=work.get("relevance_score"),
        extra={
            "concepts": concepts,
            "language": work.get("language"),
            "referenced_works": [w for w in (work.get("referenced_works") or []) if w],
            "related_works": [w for w in (work.get("related_works") or []) if w],
        },
    )
    return paper


def _filter_parts(filters: Filters) -> list[str]:
    parts = []
    if filters.year_from:
        parts.append(f"from_publication_date:{filters.year_from}-01-01")
    if filters.year_to:
        parts.append(f"to_publication_date:{filters.year_to}-12-31")
    if filters.oa:
        parts.append("is_oa:true")
    if filters.type:
        mapping = {
            "review": "review",
            "article": "article",
            "journal-article": "article",
            "preprint": "preprint",
            "clinical-trial": "article",
            "meta-analysis": "review",
        }
        parts.append(f"type:{mapping.get(filters.type.lower(), filters.type.lower())}")
    if filters.exclude_retracted:
        parts.append("is_retracted:false")
    return parts


def _fetch_works(params: dict[str, Any], http: HttpClient) -> tuple[list[Paper], int]:
    data = http.get_json(f"{BASE}/works", params=params, source="openalex")
    meta = data.get("meta") or {}
    papers = [p for p in (parse_work(w) for w in data.get("results", []) or []) if p is not None]
    return papers, int(meta.get("count", 0) or 0)


def search(query: str, filters: Filters, http: HttpClient, cfg: Config) -> SourceResult:
    started = time.monotonic()
    page = filters.offset // max(1, filters.limit) + 1
    params: dict[str, Any] = {
        "search": query,
        "per-page": min(200, filters.limit),
        "page": page,
        "select": SELECT,
    }
    params.update(_params(cfg))
    filters_out = _filter_parts(filters)
    if filters_out:
        params["filter"] = ",".join(filters_out)
    params["sort"] = {
        "citations": "cited_by_count:desc",
        "date": "publication_date:desc",
    }.get(filters.sort, "relevance_score:desc")
    try:
        papers, total = _fetch_works(params, http)
        return SourceResult("openalex", papers, total, "ok" if papers else "empty",
                            elapsed_ms=int((time.monotonic() - started) * 1000))
    except PaperError as exc:
        return SourceResult("openalex", [], None,
                            "rate_limit" if exc.type == "rate_limit" else "error",
                            error=exc.message,
                            elapsed_ms=int((time.monotonic() - started) * 1000))


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    key = _work_key(identifier)
    if not key:
        return None
    params = _params(cfg)
    params["select"] = SELECT
    try:
        data = http.get_json(f"{BASE}/works/{key}", params=params, source="openalex")
    except PaperError as exc:
        if exc.type == "not_found":
            return None
        raise
    return parse_work(data)


def _work_of(paper: Paper, http: HttpClient, cfg: Config) -> dict | None:
    work_id = paper.ids.get("openalex", "")
    if not work_id:
        resolved = get(Identifier("doi", paper.ids.get("doi", ""), paper.ids.get("doi", "")), http, cfg) \
            if paper.ids.get("doi") else None
        if resolved:
            work_id = resolved.ids.get("openalex", "")
    if not work_id:
        return None
    params = _params(cfg)
    params["select"] = SELECT
    return http.get_json(f"{BASE}/works/{work_id}", params=params, source="openalex")


def citations(paper: Paper, limit: int, offset: int, http: HttpClient, cfg: Config) -> list[Paper]:
    work_id = paper.ids.get("openalex", "")
    if not work_id:
        return []
    params: dict[str, Any] = {
        "filter": f"cites:{work_id}",
        "per-page": min(200, limit),
        "page": offset // max(1, limit) + 1,
        "sort": "cited_by_count:desc",
        "select": SELECT,
    }
    params.update(_params(cfg))
    papers, _ = _fetch_works(params, http)
    return papers


def _batch(ids: list[str], http: HttpClient, cfg: Config, limit: int) -> list[Paper]:
    clean = [_short_id(x).upper() for x in ids if x][:max(1, limit)]
    if not clean:
        return []
    params: dict[str, Any] = {
        "filter": "openalex:" + "|".join(clean),
        "per-page": min(200, len(clean)),
        "select": SELECT,
    }
    params.update(_params(cfg))
    papers, _ = _fetch_works(params, http)
    order = {x: i for i, x in enumerate(clean)}
    papers.sort(key=lambda p: order.get(p.ids.get("openalex", ""), 999))
    return papers


def references(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    work = _work_of(paper, http, cfg)
    if not work:
        return []
    return _batch([w for w in (work.get("referenced_works") or [])], http, cfg, limit)


def similar(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    work = _work_of(paper, http, cfg)
    if not work:
        return []
    return _batch([w for w in (work.get("related_works") or [])], http, cfg, limit)
