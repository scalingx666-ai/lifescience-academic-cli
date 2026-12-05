"""Source registry: one place for capabilities, presets, and dispatch."""

from __future__ import annotations

from typing import Callable

from ..config import Config
from ..errors import validation
from ..http import HttpClient
from ..ids import Identifier
from ..models import Filters, Paper, SourceResult
from . import (arxiv, biorxiv, clinicaltrials, crossref, europepmc, icite, mesh,
               openalex, pubmed, semantic, unpaywall)

SOURCES: dict[str, dict] = {
    "pubmed": {
        "module": pubmed,
        "capabilities": ["search", "get"],
        "auth": "email recommended (NCBI_API_KEY raises 3/s to 10/s)",
        "rate": "3 req/s; 10 req/s with key",
        "coverage": "biomedicine, MEDLINE",
    },
    "europepmc": {
        "module": europepmc,
        "capabilities": ["search", "get", "fulltext", "citations", "references"],
        "auth": "none",
        "rate": "~5 req/s",
        "coverage": "biomedicine + preprints + PMC full text",
    },
    "arxiv": {
        "module": arxiv,
        "capabilities": ["search", "get", "fulltext"],
        "auth": "none",
        "rate": "1 req/3 s",
        "coverage": "preprints (physics, CS, math, biology)",
    },
    "openalex": {
        "module": openalex,
        "capabilities": ["search", "get", "citations", "references", "similar"],
        "auth": "optional OPENALEX_API_KEY",
        "rate": "~10 req/s",
        "coverage": "all disciplines, OA links, citation graph",
    },
    "crossref": {
        "module": crossref,
        "capabilities": ["search", "get", "references"],
        "auth": "mailto recommended",
        "rate": "~5 req/s",
        "coverage": "DOI registry, publisher metadata",
    },
    "semantic": {
        "module": semantic,
        "capabilities": ["search", "get", "citations", "references", "similar"],
        "auth": "optional SEMANTIC_SCHOLAR_API_KEY",
        "rate": "1 req/s anonymous; heavily 429-limited",
        "coverage": "CS/AI heavy, citation graph",
    },
    "biorxiv": {
        "module": biorxiv,
        "capabilities": ["search", "get"],
        "auth": "none",
        "rate": "~2 req/s",
        "coverage": "life-science preprints (best-effort search)",
    },
    "medrxiv": {
        "module": biorxiv,
        "capabilities": ["search", "get"],
        "auth": "none",
        "rate": "~2 req/s",
        "coverage": "health-science preprints (best-effort search)",
    },
    "unpaywall": {
        "module": unpaywall,
        "capabilities": ["get"],
        "auth": "UNPAYWALL_EMAIL or PAPER_CLI_EMAIL required",
        "rate": "~5 req/s",
        "coverage": "legal OA locations for a DOI",
    },
    "icite": {
        "module": icite,
        "capabilities": ["metrics"],
        "auth": "none",
        "rate": "~5 req/s",
        "coverage": "NIH citation metrics (PMID)",
    },
    "clinicaltrials": {
        "module": clinicaltrials,
        "capabilities": ["search", "get"],
        "auth": "none",
        "rate": "~5 req/s",
        "coverage": "ClinicalTrials.gov v2",
    },
    "mesh": {
        "module": mesh,
        "capabilities": ["lookup"],
        "auth": "none",
        "rate": "NCBI 3 req/s",
        "coverage": "MeSH descriptors",
    },
}

PRESETS = {
    "all": ["pubmed", "europepmc", "arxiv", "openalex", "crossref"],
    "fast": ["openalex", "crossref", "pubmed"],
    "fastest": ["openalex", "crossref"],
    "biomed": ["pubmed", "europepmc", "biorxiv", "medrxiv"],
}

ALIASES = {
    "epmc": "europepmc",
    "europe-pmc": "europepmc",
    "europe_pmc": "europepmc",
    "s2": "semantic",
    "semanticscholar": "semantic",
    "semantic-scholar": "semantic",
    "oa": "openalex",
    "ctgov": "clinicaltrials",
    "clinical-trials": "clinicaltrials",
    "medrxiv": "medrxiv",
}


def resolve_source_spec(spec: str | None) -> list[str]:
    value = (spec or "all").strip()
    if "," not in value and value in PRESETS:
        return list(PRESETS[value])
    names = [ALIASES.get(x.strip().lower(), x.strip().lower()) for x in value.split(",") if x.strip()]
    if not names:
        raise validation("No sources selected", param="source",
                         hint="Use a preset (all, fast, fastest, biomed) or source names.")
    unknown = [x for x in names if x not in SOURCES]
    if unknown:
        raise validation(
            f"Unknown source(s): {', '.join(unknown)}",
            param="source",
            hint="Use a preset (all, fast, fastest, biomed) or one of: " + ", ".join(SOURCES),
        )
    return names


def search_source(name: str, query: str, filters: Filters, http: HttpClient,
                  cfg: Config) -> SourceResult:
    if name == "biorxiv":
        return biorxiv.search(query, filters, http, cfg, server="biorxiv")
    if name == "medrxiv":
        return biorxiv.search(query, filters, http, cfg, server="medrxiv")
    if name == "clinicaltrials":
        raise validation("ClinicalTrials.gov is not a paper source", param="source",
                         hint="Use `paper trial search <query>` instead.")
    module = SOURCES[name]["module"]
    if not hasattr(module, "search"):
        raise validation(f"Source {name} does not support search", param="source",
                         hint="Use `paper mesh` for MeSH and `paper trial search` for ClinicalTrials.gov.")
    return module.search(query, filters, http, cfg)


def get_paper(name: str, identifier: Identifier, http: HttpClient,
              cfg: Config) -> Paper | None:
    module = SOURCES[name]["module"]
    return module.get(identifier, http, cfg)
