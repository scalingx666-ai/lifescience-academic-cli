"""Resolve identifiers into merged Paper records.

One identifier may need two or three sources (e.g. DOI -> Europe PMC for the
PMID/PMCID + OpenAlex for citations/OA + Crossref for volume/pages). Fetches run
in parallel and are merged conservatively by ``merge_records``.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .config import Config
from .errors import PaperError, not_found
from .http import HttpClient
from .ids import Identifier
from .models import Paper, merge_records
from .sources import crossref, europepmc, icite, openalex, pubmed, semantic, unpaywall
from .sources import arxiv as arxiv_source


@dataclass
class Outcome:
    identifier: Identifier
    paper: Paper | None = None
    errors: list[PaperError] = field(default_factory=list)

    @property
    def error_message(self) -> str:
        return "; ".join(e.message for e in self.errors) or "not found in any source"


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs), None
    except PaperError as exc:
        return None, exc


def _sources_for(identifier: Identifier) -> list:
    if identifier.kind == "pmid":
        return [pubmed, openalex]
    if identifier.kind == "pmcid":
        return [pubmed, openalex]
    if identifier.kind == "doi":
        return [openalex, crossref]
    if identifier.kind == "arxiv":
        return [arxiv_source, openalex]
    if identifier.kind == "openalex":
        return [openalex]
    if identifier.kind == "semantic":
        return [semantic]
    return []


def resolve_one(identifier: Identifier, http: HttpClient, cfg: Config, *,
                with_oa: bool = False, with_metrics: bool = False,
                max_workers: int = 4) -> Outcome:
    outcome = Outcome(identifier)
    modules = _sources_for(identifier)
    if not modules:
        outcome.errors.append(not_found(f"No resolver for {identifier.kind}",
                                        hint="Use DOI, PMID, PMCID, arXiv, OpenAlex, or Semantic Scholar IDs."))
        return outcome

    with ThreadPoolExecutor(max_workers=min(max_workers, len(modules))) as pool:
        futures = [pool.submit(_call, module.get, identifier, http, cfg) for module in modules]
        papers = []
        for future in futures:
            paper, error = future.result()
            if error:
                if error.type != "not_found":
                    outcome.errors.append(error)
            elif paper:
                papers.append(paper)

    if not papers:
        # Europe PMC is the best fallback for biomedical IDs, but keep it off the
        # hot path because it can be slow on constrained networks.
        if identifier.kind in ("pmid", "pmcid", "doi"):
            fallback, error = _call(europepmc.get, identifier, http, cfg)
            if fallback:
                papers.append(fallback)
            elif error and error.type != "not_found":
                outcome.errors.append(error)
        if not papers:
            if not outcome.errors:
                outcome.errors.append(not_found(f"No record found for {identifier.raw}"))
            return outcome

    enriched: list[Paper] = []
    for paper in papers:
        enriched.append(paper)
        # arXiv DOI is a synthetic DOI; OpenAlex can resolve it for citations.
        if identifier.kind == "arxiv" and paper.ids.get("doi"):
            extra, error = _call(openalex.get,
                                 Identifier("doi", paper.ids["doi"], paper.ids["doi"]), http, cfg)
            if error is None and extra:
                enriched.append(extra)

    merged = merge_records(enriched)[0]

    if identifier.kind == "doi" and not merged.ids.get("pmid") and not merged.ids.get("pmcid"):
        fallback, error = _call(europepmc.get, identifier, http, cfg)
        if fallback:
            merged = merge_records([merged, fallback])[0]

    if with_oa and merged.ids.get("doi") and (merged.oa is not True or not merged.pdf_url):
        oa_paper, error = _call(unpaywall.get, Identifier("doi", merged.ids["doi"], merged.ids["doi"]),
                                http, cfg)
        if error is None and oa_paper:
            merged = merge_records([merged, oa_paper])[0]

    if with_metrics and merged.ids.get("pmid"):
        metrics = icite.fetch([merged.ids["pmid"]], http, cfg).get(merged.ids["pmid"])
        if metrics:
            merged.extra["metrics"] = metrics
            if merged.citations is None:
                merged.citations = metrics.get("citation_count")

    if merged.ids.get("pmcid") and merged.oa is None:
        merged.oa = True
    if merged.pdf_url and merged.oa is None:
        merged.oa = True
    outcome.paper = merged
    return outcome


def resolve_many(identifiers: list[Identifier], http: HttpClient, cfg: Config, *,
                 with_oa: bool = False, with_metrics: bool = False,
                 max_workers: int = 6) -> list[Outcome]:
    if not identifiers:
        return []
    with ThreadPoolExecutor(max_workers=min(max_workers, len(identifiers))) as pool:
        futures = [pool.submit(resolve_one, ident, http, cfg, with_oa=with_oa,
                               with_metrics=with_metrics) for ident in identifiers]
        return [future.result() for future in futures]


def resolve_for_fulltext(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    """Fast path for full-text: PubMed/arXiv first, then the general resolver.

    Europe PMC is excellent for full text but can be slow on constrained
    networks; PMC efetch is usually faster, so we only pay for EPMC metadata
    when the primary resolver fails.
    """
    if identifier.kind in ("pmid", "pmcid", "doi"):
        paper, error = _call(pubmed.get, identifier, http, cfg)
        if paper:
            return paper
    if identifier.kind == "arxiv":
        paper, error = _call(arxiv_source.get, identifier, http, cfg)
        if paper:
            return paper
    outcome = resolve_one(identifier, http, cfg, with_oa=True)
    return outcome.paper


def convert_ids(identifier: Identifier, http: HttpClient, cfg: Config) -> dict:
    """Resolve one identifier into every ID we can discover."""
    outcome = resolve_one(identifier, http, cfg, with_oa=False)
    if outcome.paper:
        return {
            "input": identifier.raw,
            "status": "ok",
            "ids": outcome.paper.ids,
            "title": outcome.paper.title,
            "year": outcome.paper.year,
            "sources": outcome.paper.source,
        }
    # Semantic Scholar can see some records that OpenAlex/EPMC do not.
    paper, error = _call(semantic.get, identifier, http, cfg)
    if error is None and paper:
        return {"input": identifier.raw, "status": "ok", "ids": paper.ids,
                "title": paper.title, "year": paper.year, "sources": paper.source}
    return {"input": identifier.raw, "status": "not_found", "ids": {},
            "error": outcome.error_message}
