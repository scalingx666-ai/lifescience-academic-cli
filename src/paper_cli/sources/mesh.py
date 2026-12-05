"""MeSH descriptor lookup through NCBI E-utilities (db=mesh)."""

from __future__ import annotations

from typing import Any

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


def _base_params(cfg: Config) -> dict[str, Any]:
    params: dict[str, Any] = {"tool": "paper-cli"}
    if cfg.email:
        params["email"] = cfg.email
    if cfg.ncbi_api_key:
        params["api_key"] = cfg.ncbi_api_key
    return params


def lookup(term: str, limit: int, http: HttpClient, cfg: Config) -> list[dict]:
    params = _base_params(cfg)
    params.update({"db": "mesh", "term": term, "retmode": "json",
                   "retmax": max(limit * 10, 20)})
    data = http.get_json(f"{BASE}/esearch.fcgi", params=params, source="pubmed")
    ids = [str(x) for x in (data.get("esearchresult", {}).get("idlist") or [])]
    if not ids:
        return []
    results = summary(ids, http, cfg)
    needle = term.strip().casefold()

    def rank(item: dict) -> tuple[int, int]:
        name = str(item.get("name") or "").casefold()
        if name == needle:
            return (0, len(name))
        if name.startswith(needle):
            return (1, len(name))
        if needle in name:
            return (2, len(name))
        return (3, len(name))

    results.sort(key=rank)
    return results[:limit]


def _resolve_ui(ids: list[str], http: HttpClient, cfg: Config) -> list[str]:
    """esummary wants numeric UIDs; descriptor UI like D003920 needs esearch first."""
    numeric = [str(x) for x in ids if str(x).isdigit()]
    uis = [str(x) for x in ids if not str(x).isdigit()]
    if not uis:
        return numeric
    params = _base_params(cfg)
    params.update({"db": "mesh", "term": " OR ".join(f"{ui}[UI]" for ui in uis),
                   "retmode": "json", "retmax": len(uis)})
    data = http.get_json(f"{BASE}/esearch.fcgi", params=params, source="pubmed")
    found = [str(x) for x in (data.get("esearchresult", {}).get("idlist") or [])]
    return numeric + found


def summary(ids: list[str], http: HttpClient, cfg: Config) -> list[dict]:
    ids = _resolve_ui(ids, http, cfg)
    if not ids:
        return []
    params = _base_params(cfg)
    params.update({"db": "mesh", "id": ",".join(ids), "retmode": "json"})
    data = http.get_json(f"{BASE}/esummary.fcgi", params=params, source="pubmed")
    result = data.get("result") or {}
    out = []
    for uid in result.get("uids", []):
        item = result.get(str(uid)) or {}
        tree_numbers = []
        for link in item.get("ds_idxlinks") or []:
            if isinstance(link, dict) and link.get("treenum"):
                tree_numbers.append(link["treenum"])
        name = (item.get("ds_meshterms") or [""])[0] if item.get("ds_meshterms") else ""
        out.append({
            "ui": item.get("ds_meshui") or f"D{uid}",
            "name": name,
            "record_type": item.get("ds_recordtype", ""),
            "tree_numbers": sorted(set(tree_numbers)),
            "scope_note": item.get("ds_scopenote", ""),
            "entry_terms": item.get("ds_meshterms", [])[1:],
            "subheadings": item.get("ds_subheading", []),
            "year_introduced": item.get("ds_yearintroduced", ""),
            "pubmed_query": f'"{name}"[MeSH Terms]' if name else "",
        })
    return out
