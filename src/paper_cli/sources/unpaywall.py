"""Unpaywall: DOI → legal open-access locations. Requires an email."""

from __future__ import annotations

from ..config import Config
from ..errors import PaperError, config_error
from ..http import HttpClient
from ..ids import Identifier
from ..models import Paper
from ..textutil import clean_text

BASE = "https://api.unpaywall.org/v2"


def get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None:
    if identifier.kind != "doi":
        return None
    email = cfg.unpaywall_email or cfg.email
    if not email or email.endswith("@example.org"):
        raise config_error(
            "Unpaywall requires a real contact email",
            hint="Set PAPER_CLI_EMAIL=you@example.org (or UNPAYWALL_EMAIL) and retry.",
        )
    try:
        data = http.get_json(f"{BASE}/{identifier.value}",
                             params={"email": email}, source="unpaywall")
    except PaperError as exc:
        if exc.type == "not_found":
            return None
        raise
    best = data.get("best_oa_location") or {}
    z_authors = data.get("z_authors") or []
    authors = []
    for author in z_authors:
        if isinstance(author, dict):
            name = " ".join(x for x in (author.get("given"), author.get("family")) if x)
            if name:
                authors.append(clean_text(name))
    year = data.get("year")
    return Paper(
        ids={"doi": str(data.get("doi") or identifier.value).lower()},
        title=clean_text(data.get("title") or ""),
        authors=authors,
        journal=clean_text(data.get("journal_name") or ""),
        year=int(year) if str(year or "").isdigit() else None,
        date=str(data.get("published_date") or ""),
        type="article",
        url=str(best.get("url") or (f"https://doi.org/{identifier.value}")),
        pdf_url=str(best.get("url_for_pdf") or ""),
        oa=bool(data.get("is_oa")),
        oa_status=str(data.get("oa_status") or ""),
        license=str(best.get("license") or ""),
        source=["unpaywall"],
        extra={
            "host_type": best.get("host_type"),
            "version": best.get("version"),
            "oa_locations": [
                {"url": loc.get("url"), "pdf_url": loc.get("url_for_pdf"),
                 "host_type": loc.get("host_type"), "version": loc.get("version"),
                 "license": loc.get("license")}
                for loc in (data.get("oa_locations") or []) if isinstance(loc, dict)
            ],
        },
    )
