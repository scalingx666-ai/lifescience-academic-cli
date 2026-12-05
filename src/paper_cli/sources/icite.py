"""NIH iCite citation metrics (PMID based)."""

from __future__ import annotations

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient

BASE = "https://icite.od.nih.gov/api/pubs"
FIELDS = ("pmid,citation_count,relative_citation_ratio,nih_percentile,year,title,"
          "doi,journal,is_clinical,apt,update_date")


def fetch(pmids: list[str], http: HttpClient, cfg: Config) -> dict[str, dict]:
    out: dict[str, dict] = {}
    clean = [p for p in pmids if p and p.isdigit()]
    for start in range(0, len(clean), 100):
        chunk = clean[start:start + 100]
        try:
            data = http.get_json(BASE, params={"pmids": ",".join(chunk), "fl": FIELDS},
                                 source="icite")
        except PaperError:
            continue
        for rec in data.get("data", []) or []:
            pmid = str(rec.get("pmid") or "")
            if pmid:
                out[pmid] = rec
    return out


def metrics_for_pmid(pmid: str, http: HttpClient, cfg: Config) -> dict | None:
    return fetch([pmid], http, cfg).get(str(pmid))
