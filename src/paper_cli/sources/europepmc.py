"""Europe PMC REST: search, records, JATS full text, citations, references."""

from __future__ import annotations

import time
from typing import Any

from ..config import Config
from ..errors import PaperError, not_found
from ..http import HttpClient
from ..ids import Identifier
from ..models import Filters, Paper, SourceResult
from ..textutil import clean_text

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"

TYPE_QUERY = {
    "review": 'PUB_TYPE:"review"',
    "systematic-review": 'PUB_TYPE:"systematic review"',
    "meta-analysis": 'PUB_TYPE:"meta-analysis"',
    "clinical-trial": 'PUB_TYPE:"clinical trial"',
    "preprint": "SRC:PPR",
}


def _build_query(query: str, filters: Filters) -> str:
    terms = [query.strip() or "*"]
    if filters.year_from or filters.year_to:
        start = filters.year_from or 1800
        end = filters.year_to or 3000
        terms.append(f"PUB_YEAR:[{start} TO {end}]")
    if filters.oa:
        terms.append("OPEN_ACCESS:Y")
    if filters.type:
        clause = TYPE_QUERY.get(filters.type.lower())
        terms.append(clause or f'PUB_TYPE:"{filters.type}"')
    if filters.author:
        terms.append(f'AUTH:"{filters.author}"')
    if filters.journal:
        terms.append(f'JOURNAL:"{filters.journal}"')
    if filters.mesh:
        terms.append(f'MESH:"{filters.mesh}"')
    query_str = " AND ".join(terms)
    if filters.no_preprints:
        query_str = f"({query_str}) NOT SRC:PPR"
    return query_str


def _authors(item: dict) -> list[str]:
    out = []
    author_list = (item.get("authorList") or {}).get("author") or []
    if isinstance(author_list, list):
        for author in author_list:
            if isinstance(author, dict):
                last = clean_text(author.get("lastName") or "")
                first = clean_text(author.get("firstName") or "")
                if last:
                    name = f"{last}, {first}" if first else last
                else:
                    name = clean_text(author.get("fullName") or "") or " ".join(
                        x for x in (author.get("firstName"), author.get("lastName")) if x)
                if name:
                    out.append(name)
    if not out and item.get("authorString"):
        out = [clean_text(a) for a in str(item["authorString"]).rstrip(".").split(",") if clean_text(a)]
    return out


def _date(item: dict) -> tuple[int | None, str]:
    for key in ("firstPublicationDate", "electronicPublicationDate"):
        value = item.get(key)
        if isinstance(value, str) and len(value) >= 4 and value[:4].isdigit():
            return int(value[:4]), value[:10]
    year = item.get("pubYear")
    if str(year or "").isdigit():
        return int(year), str(year)
    journal = item.get("journalInfo") or {}
    value = journal.get("printPublicationDate") or journal.get("dateOfPublication")
    if isinstance(value, str) and value[:4].isdigit():
        return int(value[:4]), value[:10]
    return None, ""


def _type(item: dict) -> str:
    types = [str(t).casefold() for t in ((item.get("pubTypeList") or {}).get("pubType") or [])]
    if item.get("source") == "PPR" or "preprint" in types:
        return "preprint"
    if "review" in types or "systematic review" in types:
        return "review"
    if "meta-analysis" in types:
        return "meta-analysis"
    if any("clinical trial" in t for t in types):
        return "clinical-trial"
    return "article"


def _pdf_url(item: dict) -> str:
    urls = ((item.get("fullTextUrlList") or {}).get("fullTextUrl") or [])
    if isinstance(urls, dict):
        urls = [urls]
    for entry in urls:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("documentStyle", "")).lower() == "pdf" and entry.get("url"):
            return str(entry["url"])
    return ""


def _mesh(item: dict) -> list[str]:
    headings = ((item.get("meshHeadingList") or {}).get("meshHeading") or [])
    out = []
    for heading in headings:
        if isinstance(heading, dict):
            name = heading.get("descriptorName") or heading.get("name")
            if name:
                out.append(clean_text(str(name)))
    return out


def parse_item(item: dict) -> Paper | None:
    if not isinstance(item, dict):
        return None
    pmid = str(item.get("pmid") or "") or (str(item["id"]) if item.get("source") == "MED" and item.get("id") else "")
    pmcid = str(item.get("pmcid") or "")
    doi = str(item.get("doi") or "").lower()
    epmc_id = str(item.get("id") or pmid or pmcid)
    title = clean_text(str(item.get("title") or ""))
    if not title:
        return None
    if not pmid and not pmcid and not doi:
        if str(item.get("source")) == "DOI" and item.get("id"):
            doi = str(item["id"]).lower()
        else:
            return None
    year, date = _date(item)
    journal = clean_text(str(((item.get("journalInfo") or {}).get("journal") or {}).get("title") or ""))
    abstract = clean_text(str(item.get("abstractText") or ""))
    oa_raw = item.get("isOpenAccess")
    oa = oa_raw == "Y" if oa_raw is not None else None
    citations = item.get("citedByCount")
    try:
        citations = int(citations) if citations is not None else None
    except (TypeError, ValueError):
        citations = None
    paper = Paper(
        ids={"pmid": pmid, "pmcid": pmcid, "doi": doi},
        title=title,
        authors=_authors(item),
        abstract=abstract,
        journal=journal,
        year=year,
        date=date,
        type=_type(item),
        volume=str(item.get("journalVolume") or ""),
        issue=str(item.get("issue") or ""),
        pages=str(item.get("pageInfo") or ""),
        url=f"https://europepmc.org/article/{item.get('source', 'MED')}/{epmc_id}",
        pdf_url=_pdf_url(item),
        oa=oa,
        oa_status="open" if oa else "",
        license=str(((item.get("license") or {}).get("licenseType") or "") if isinstance(item.get("license"), dict) else ""),
        citations=citations,
        source=["europepmc"],
        extra={"epmc_id": epmc_id, "epmc_source": item.get("source", ""),
               "mesh": _mesh(item), "pub_types": (item.get("pubTypeList") or {}).get("pubType", [])},
    )
    return paper


def search(query: str, filters: Filters, http: HttpClient, cfg: Config) -> SourceResult:
    started = time.monotonic()
    page_size = min(1000, max(1, filters.limit + filters.offset))
    params: dict[str, Any] = {
        "query": _build_query(query, filters),
        "format": "json",
        "pageSize": page_size,
        "resultType": "core",
        "cursorMark": "*",
    }
    if filters.sort == "citations":
        params["sort"] = "CITED desc"
    elif filters.sort == "date":
        params["sort"] = "P_PDATE_D desc"
    try:
        data = http.get_json(f"{BASE}/search", params=params, source="europepmc")
        result = data.get("resultList", {}).get("result", []) or []
        total = int(data.get("hitCount", 0) or 0)
        papers = [p for p in (parse_item(item) for item in result) if p is not None]
        papers = papers[filters.offset:filters.offset + filters.limit]
        status = "ok" if papers else "empty"
        return SourceResult("europepmc", papers, total, status,
                            elapsed_ms=int((time.monotonic() - started) * 1000))
    except PaperError as exc:
        return SourceResult("europepmc", [], None,
                            "rate_limit" if exc.type == "rate_limit" else "error",
                            error=exc.message,
                            elapsed_ms=int((time.monotonic() - started) * 1000))


def _search_one(query: str, http: HttpClient) -> Paper | None:
    data = http.get_json(f"{BASE}/search",
                         params={"query": query, "format": "json", "pageSize": 1,
                                 "resultType": "core"}, source="europepmc")
    result = data.get("resultList", {}).get("result", []) or []
    return parse_item(result[0]) if result else None


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    if identifier.kind == "doi":
        return _search_one(f'DOI:"{identifier.value}"', http)
    if identifier.kind == "pmid":
        return _search_one(f"EXT_ID:{identifier.value} AND SRC:MED", http)
    if identifier.kind == "pmcid":
        return _search_one(f"PMCID:{identifier.value}", http)
    if identifier.kind == "arxiv":
        return _search_one(f'DOI:"10.48550/arXiv.{identifier.value}"', http)
    return None


def fulltext_xml(paper: Paper, http: HttpClient) -> tuple[str, str]:
    """Return (xml, via). Tries the known Europe PMC path variants, then PMC."""
    pmcid = paper.ids.get("pmcid", "")
    source = paper.extra.get("epmc_source", "")
    epmc_id = paper.extra.get("epmc_id", "")
    candidates = []
    if pmcid:
        candidates.append((f"{BASE}/{pmcid}/fullTextXML", "europepmc"))
        candidates.append((f"{BASE}/PMC/{pmcid}/fullTextXML", "europepmc"))
    if source and epmc_id:
        candidates.append((f"{BASE}/{source}/{epmc_id}/fullTextXML", "europepmc"))
    last: PaperError | None = None
    for url, via in candidates:
        try:
            resp = http.request(url, accept="application/xml", source="europepmc",
                                cache_ttl=7 * 24 * 3600, timeout=12, retries=0)
            if resp.text.lstrip().startswith("<"):
                return resp.text, via
        except PaperError as exc:
            last = exc
            continue
    if last:
        raise not_found("No open-access full text in Europe PMC", source="europepmc",
                        hint="Try `paper pdf` for an OA PDF, or `paper get` for the abstract.")
    raise not_found("No PMCID available for full text", source="europepmc",
                    hint="Resolve the DOI with `paper convert` first.")


def _relation(paper: Paper, kind: str, limit: int, http: HttpClient) -> list[Paper]:
    source = paper.extra.get("epmc_source", "")
    epmc_id = paper.extra.get("epmc_id", "")
    if not source or not epmc_id:
        if paper.ids.get("pmid"):
            source, epmc_id = "MED", paper.ids["pmid"]
        elif paper.ids.get("pmcid"):
            source, epmc_id = "PMC", paper.ids["pmcid"]
    if not source or not epmc_id:
        return []
    url = f"{BASE}/{source}/{epmc_id}/{kind}"
    data = http.get_json(url, params={"format": "json", "pageSize": min(1000, limit)},
                         source="europepmc")
    key = "citationList" if kind == "citations" else "referenceList"
    items = ((data.get(key) or {}).get("citation" if kind == "citations" else "reference") or [])
    out: list[Paper] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        ids = {
            "pmid": str(item.get("id") or "") if item.get("source") == "MED" else "",
            "doi": str(item.get("doi") or "").lower(),
        }
        if item.get("source") == "PMC" and item.get("id"):
            ids["pmcid"] = str(item["id"]).upper()
        title = clean_text(str(item.get("title") or ""))
        out.append(Paper(
            ids=ids,
            title=title or str(item.get("unstructured") or ""),
            authors=[clean_text(a) for a in str(item.get("authorString") or "").rstrip(".").split(",") if clean_text(a)],
            journal=clean_text(str(item.get("journalAbbreviation") or "")),
            year=int(item["pubYear"]) if str(item.get("pubYear") or "").isdigit() else None,
            citations=int(item["citedByCount"]) if str(item.get("citedByCount") or "").isdigit() else None,
            type="article",
            source=["europepmc"],
            extra={"relation": kind},
        ))
    return out


def citations(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    return _relation(paper, "citations", limit, http)


def references(paper: Paper, limit: int, http: HttpClient, cfg: Config) -> list[Paper]:
    return _relation(paper, "references", limit, http)
