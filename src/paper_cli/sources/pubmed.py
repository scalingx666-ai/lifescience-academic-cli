"""PubMed via NCBI E-utilities.

Search -> esearch(JSON) -> efetch(XML). No HTML scraping. Full text is not
available here; PMC is resolved by the fulltext command.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient
from ..ids import Identifier
from ..models import Filters, Paper, SourceResult
from ..textutil import clean_text, expand_pages
from . import icite

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
TYPE_TAGS = {
    "review": "Review[pt]",
    "systematic-review": "Systematic Review[pt]",
    "meta-analysis": "Meta-Analysis[pt]",
    "clinical-trial": "Clinical Trial[pt]",
    "randomized-controlled-trial": "Randomized Controlled Trial[pt]",
    "case-reports": "Case Reports[pt]",
    "preprint": "Preprint[pt]",
    "journal-article": "Journal Article[pt]",
    "article": "Journal Article[pt]",
}


def _base_params(cfg: Config) -> dict[str, Any]:
    params: dict[str, Any] = {"tool": "paper-cli"}
    if cfg.email:
        params["email"] = cfg.email
    if cfg.ncbi_api_key:
        params["api_key"] = cfg.ncbi_api_key
    return params


def _build_term(query: str, filters: Filters) -> str:
    term = query.strip()
    if not term:
        term = "all[sb]"
    if filters.author:
        term += f' AND "{filters.author}"[Author]'
    if filters.journal:
        term += f' AND "{filters.journal}"[Journal]'
    if filters.mesh:
        term += f' AND "{filters.mesh}"[MeSH Terms]'
    if filters.type:
        tag = TYPE_TAGS.get(filters.type.lower())
        if tag:
            term += f" AND {tag}"
        else:
            term += f' AND "{filters.type}"[Publication Type]'
    if filters.oa:
        term += " AND free full text[sb]"
    if filters.no_preprints:
        term += " NOT preprint[pt]"
    if filters.exclude_retracted:
        term += " NOT retracted publication[pt]"
    return term


def _text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return clean_text("".join(node.itertext()))


def _month_number(value: str) -> int | None:
    if not value:
        return None
    if value.isdigit():
        return max(1, min(12, int(value)))
    months = {m.casefold(): i for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
    for name, index in months.items():
        if value.casefold().startswith(name):
            return index
    return None


def _date_from(article: ET.Element, citation: ET.Element) -> tuple[int | None, str]:
    for path in (".//ArticleDate", ".//JournalIssue/PubDate", ".//DateCompleted"):
        node = article.find(path)
        if node is None:
            continue
        year = _text(node.find("Year"))
        month = _text(node.find("Month"))
        day = _text(node.find("Day"))
        medline = _text(node.find("MedlineDate"))
        if year.isdigit():
            month_num = _month_number(month)
            iso = f"{year}-{month_num:02d}-{int(day):02d}" if month_num and day.isdigit() else (
                f"{year}-{month_num:02d}" if month_num else year)
            return int(year), iso
        if medline:
            m = re.search(r"(19|20)\d{2}", medline)
            if m:
                return int(m.group(0)), m.group(0)
    pubdate = citation.find(".//PubMedPubDate[@PubStatus='pubmed']")
    if pubdate is not None:
        year = _text(pubdate.find("Year"))
        month = _month_number(_text(pubdate.find("Month")))
        day = _text(pubdate.find("Day"))
        if year.isdigit():
            return int(year), (f"{year}-{month:02d}-{int(day):02d}" if month and day.isdigit() else year)
    return None, ""


def _pub_type(types: list[str]) -> str:
    lowered = [t.casefold() for t in types]
    if "retracted publication" in lowered:
        return "retracted"
    if "review" in lowered or "systematic review" in lowered:
        return "review"
    if "meta-analysis" in lowered:
        return "meta-analysis"
    if "preprint" in lowered:
        return "preprint"
    if any("clinical trial" in t for t in lowered):
        return "clinical-trial"
    return "article"


def parse_article(elem: ET.Element) -> Paper | None:
    citation = elem.find("MedlineCitation")
    if citation is None:
        return None
    article = citation.find("Article")
    if article is None:
        book = elem.find(".//BookDocument")
        if book is None:
            return None
        pmid = _text(book.find("PMID"))
        title = _text(book.find("ArticleTitle")) or _text(book.find("Book/BookTitle"))
        if not pmid or not title:
            return None
        authors = []
        for author in book.findall(".//AuthorList/Author"):
            name = _text(author.find("LastName"))
            initials = _text(author.find("Initials"))
            collective = _text(author.find("CollectiveName"))
            authors.append(f"{name} {initials}".strip() if name else collective)
        return Paper(ids={"pmid": pmid}, title=title, authors=[a for a in authors if a],
                     journal=_text(book.find("Book/BookTitle")), type="book",
                     url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", source=["pubmed"],
                     abstract=_text(book.find("Abstract/AbstractText")))

    pmid = _text(citation.find("PMID"))
    title = _text(article.find("ArticleTitle"))
    if not pmid or not title:
        return None

    authors: list[str] = []
    for author in article.findall(".//AuthorList/Author"):
        last = _text(author.find("LastName"))
        fore = _text(author.find("ForeName")) or _text(author.find("Initials"))
        collective = _text(author.find("CollectiveName"))
        if last:
            authors.append(f"{last}, {fore}".strip(", ") if fore else last)
        elif collective:
            authors.append(collective)

    abstract_parts = []
    for part in article.findall(".//Abstract/AbstractText"):
        label = part.attrib.get("Label", "")
        text = _text(part)
        if text:
            abstract_parts.append(f"{label}: {text}" if label else text)
    abstract = "\n".join(abstract_parts)

    journal = _text(article.find("Journal/Title"))
    journal_abbrev = _text(article.find("Journal/ISOAbbreviation"))
    year, date = _date_from(article, citation)

    doi = ""
    for node in article.findall("ELocationID"):
        if node.attrib.get("EIdType") == "doi" and node.text:
            doi = node.text.strip().lower()
            break
    pmcid = ""
    for node in elem.findall(".//PubmedData/ArticleIdList/ArticleId"):
        kind = node.attrib.get("IdType", "")
        if kind == "doi" and not doi and node.text:
            doi = node.text.strip().lower()
        elif kind == "pmc" and node.text:
            pmcid = node.text.strip().upper()

    types = [_text(t) for t in article.findall(".//PublicationTypeList/PublicationType")]
    mesh = [_text(m) for m in article.findall(".//MeshHeadingList/MeshHeading/DescriptorName")]
    keywords = [_text(k) for k in citation.findall(".//KeywordList/Keyword")]
    language = _text(article.find("Language"))
    volume = _text(article.find("Journal/JournalIssue/Volume"))
    issue = _text(article.find("Journal/JournalIssue/Issue"))
    pages = _text(article.find("Pagination/MedlinePgn")) or _text(article.find("Pagination/StartPage"))
    retracted = "retracted publication" in [t.casefold() for t in types]
    notices = []
    for cc in elem.findall(".//CommentsCorrectionsList/CommentsCorrections"):
        notices.append({"type": cc.attrib.get("RefType", ""), "pmid": _text(cc.find("PMID"))})

    return Paper(
        ids={"pmid": pmid, "doi": doi, "pmcid": pmcid},
        title=title,
        authors=[a for a in authors if a],
        abstract=abstract,
        journal=journal or journal_abbrev,
        year=year,
        date=date,
        type=_pub_type(types),
        volume=volume,
        issue=issue,
        pages=expand_pages(pages),
        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        oa=bool(pmcid) or None,
        citations=None,
        retracted=retracted,
        source=["pubmed"],
        extra={"mesh": [m for m in mesh if m], "keywords": [k for k in keywords if k],
               "publication_types": [t for t in types if t], "language": language,
               "journal_abbrev": journal_abbrev, "notices": notices},
    )


def _fetch_xml(pmids: list[str], http: HttpClient, cfg: Config) -> list[Paper]:
    if not pmids:
        return []
    params = _base_params(cfg)
    params.update({"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"})
    resp = http.request(f"{BASE}/efetch.fcgi", params=params, accept="application/xml",
                        source="pubmed")
    try:
        root = ET.fromstring(resp.body)
    except ET.ParseError as exc:
        from ..errors import upstream

        raise upstream("PubMed returned malformed XML", source="pubmed",
                       hint="Retry with --no-cache; if it persists, the record may be withdrawn.") from exc
    order = {pmid: i for i, pmid in enumerate(pmids)}
    papers = [p for p in (parse_article(el) for el in root.findall(".//PubmedArticle"))
              if p is not None]
    papers.sort(key=lambda p: order.get(p.ids.get("pmid", ""), 999))
    return papers


def search(query: str, filters: Filters, http: HttpClient, cfg: Config) -> SourceResult:
    import time

    started = time.monotonic()
    params = _base_params(cfg)
    sort = "pub_date" if filters.sort == "date" else "relevance"
    params.update({
        "db": "pubmed", "term": _build_term(query, filters),
        "retmax": filters.limit, "retstart": filters.offset,
        "retmode": "json", "sort": sort,
    })
    if filters.year_from:
        params["mindate"] = str(filters.year_from)
        params["maxdate"] = str(filters.year_to or 3000)
        params["datetype"] = "pdat"
    try:
        data = http.get_json(f"{BASE}/esearch.fcgi", params=params, source="pubmed")
        result = data.get("esearchresult", {})
        ids = [str(x) for x in result.get("idlist", [])]
        total = int(result.get("count", 0) or 0)
        if not ids:
            note = ""
            warnings = result.get("warninglist") or {}
            if isinstance(warnings, dict):
                note = "; ".join(str(v) for v in warnings.values() if v)
            return SourceResult("pubmed", [], total, "empty",
                                elapsed_ms=int((time.monotonic() - started) * 1000), note=note)
        papers = _fetch_xml(ids, http, cfg)
        if filters.sort == "citations":
            metrics = icite.fetch([p.ids.get("pmid", "") for p in papers], http, cfg)
            for paper in papers:
                rec = metrics.get(paper.ids.get("pmid", ""))
                if rec:
                    paper.citations = rec.get("citation_count")
            papers.sort(key=lambda p: -(p.citations or 0))
        return SourceResult("pubmed", papers, total, "ok",
                            elapsed_ms=int((time.monotonic() - started) * 1000))
    except PaperError as exc:
        return SourceResult("pubmed", [], None,
                            "rate_limit" if exc.type == "rate_limit" else "error",
                            error=exc.message,
                            elapsed_ms=int((time.monotonic() - started) * 1000))


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    if identifier.kind == "pmid":
        papers = _fetch_xml([identifier.value], http, cfg)
        return papers[0] if papers else None
    if identifier.kind == "pmcid":
        params = _base_params(cfg)
        params.update({"db": "pubmed", "term": f"{identifier.value}[pmcid]",
                       "retmode": "json", "retmax": 1})
        data = http.get_json(f"{BASE}/esearch.fcgi", params=params, source="pubmed")
        ids = data.get("esearchresult", {}).get("idlist", [])
        return _fetch_xml(ids[:1], http, cfg)[0] if ids else None
    if identifier.kind == "doi":
        params = _base_params(cfg)
        params.update({"db": "pubmed", "term": f'"{identifier.value}"[DOI]',
                       "retmode": "json", "retmax": 1})
        data = http.get_json(f"{BASE}/esearch.fcgi", params=params, source="pubmed")
        ids = data.get("esearchresult", {}).get("idlist", [])
        return _fetch_xml(ids[:1], http, cfg)[0] if ids else None
    return None


def search_by_pmid_list(pmids: list[str], http: HttpClient, cfg: Config) -> list[Paper]:
    return _fetch_xml(pmids, http, cfg)


def fetch_pmc_xml(pmcid: str, http: HttpClient, cfg: Config) -> str:
    params = _base_params(cfg)
    raw = pmcid.upper()
    if raw.startswith("PMC"):
        raw = raw[3:]
    params.update({"db": "pmc", "id": raw, "retmode": "xml"})
    resp = http.request(f"{BASE}/efetch.fcgi", params=params, accept="application/xml",
                        source="pmc", cache_ttl=7 * 24 * 3600, timeout=25, retries=1)
    if "<article" not in resp.text[:2000]:
        from ..errors import not_found

        raise not_found(f"PMC has no full text for {pmcid}", source="pmc")
    return resp.text
