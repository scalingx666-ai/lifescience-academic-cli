"""Identifier detection, normalization, and canonical ordering."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

from .errors import validation

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.IGNORECASE)
PMID_RE = re.compile(r"^\d{1,9}$")
PMCID_RE = re.compile(r"^PMC\d+$", re.IGNORECASE)
ARXIV_RE = re.compile(
    r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$", re.IGNORECASE
)
OPENALEX_RE = re.compile(r"^W\d+$", re.IGNORECASE)
NCT_RE = re.compile(r"^NCT\d{8}$", re.IGNORECASE)
S2_RE = re.compile(r"^[0-9a-f]{40}$", re.IGNORECASE)

KIND_ORDER = ("pmid", "doi", "pmcid", "arxiv", "openalex", "semantic", "nct")


@dataclass(frozen=True)
class Identifier:
    kind: str
    value: str
    raw: str

    @property
    def is_strong(self) -> bool:
        return self.kind in KIND_ORDER


def _from_url(raw: str) -> Identifier | None:
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    path = urllib.parse.unquote(parsed.path)
    if host in ("doi.org", "dx.doi.org"):
        return Identifier("doi", path.lstrip("/").lower(), raw)
    if host.endswith("pubmed.ncbi.nlm.nih.gov"):
        m = re.search(r"/(\d+)", path)
        if m:
            return Identifier("pmid", m.group(1), raw)
    if host.endswith("pmc.ncbi.nlm.nih.gov"):
        m = re.search(r"/(PMC\d+)", path, re.IGNORECASE)
        if m:
            return Identifier("pmcid", m.group(1).upper(), raw)
    if host.endswith("arxiv.org"):
        m = re.search(r"/(?:abs|pdf|html)/(.+?)(?:\.pdf)?$", path)
        if m:
            return Identifier("arxiv", m.group(1), raw)
    if host == "openalex.org" or host.endswith(".openalex.org"):
        m = re.search(r"/(W\d+)", path, re.IGNORECASE)
        if m:
            return Identifier("openalex", m.group(1).upper(), raw)
    if host.endswith("clinicaltrials.gov"):
        m = re.search(r"/(NCT\d{8})", path, re.IGNORECASE)
        if m:
            return Identifier("nct", m.group(1).upper(), raw)
    if host.endswith("semanticscholar.org"):
        m = re.search(r"/paper/(?:[^/]+/)?([0-9a-f]{40})", path, re.IGNORECASE)
        if m:
            return Identifier("semantic", m.group(1).lower(), raw)
    return None


def parse_identifier(raw: str, *, id_type: str = "auto") -> Identifier:
    text = (raw or "").strip().strip("<>").strip()
    if not text:
        raise validation("Empty identifier", param="id", hint="Pass a DOI, PMID, PMCID, arXiv, OpenAlex, or NCT ID.")
    forced = (id_type or "auto").lower()
    if forced != "auto":
        value = _strip_prefix(text, forced)
        if forced == "doi":
            value = value.lower()
        elif forced == "pmcid":
            value = value.upper() if value.upper().startswith("PMC") else f"PMC{value}"
        elif forced == "nct":
            value = value.upper()
        elif forced == "openalex":
            value = value.upper()
        return Identifier(forced, value, raw)

    url_id = _from_url(text)
    if url_id:
        return url_id

    lowered = text.lower()
    for prefix, kind in (("doi:", "doi"), ("pmid:", "pmid"), ("pmcid:", "pmcid"),
                         ("pmc:", "pmcid"), ("arxiv:", "arxiv"), ("openalex:", "openalex"),
                         ("s2:", "semantic"), ("semanticscholar:", "semantic"),
                         ("nct:", "nct")):
        if lowered.startswith(prefix):
            value = text[len(prefix):].strip()
            return parse_identifier(value, id_type=kind)

    if DOI_RE.match(text):
        return Identifier("doi", text.rstrip(".,;)").lower(), raw)
    if PMCID_RE.match(text):
        return Identifier("pmcid", text.upper(), raw)
    if PMID_RE.match(text):
        return Identifier("pmid", text, raw)
    if ARXIV_RE.match(text):
        return Identifier("arxiv", text, raw)
    if OPENALEX_RE.match(text):
        return Identifier("openalex", text.upper(), raw)
    if NCT_RE.match(text):
        return Identifier("nct", text.upper(), raw)
    if S2_RE.match(text):
        return Identifier("semantic", text.lower(), raw)

    raise validation(
        f"Unrecognized identifier: {raw!r}",
        param="id",
        hint="Use DOI (10.x/...), PMID (123), PMCID (PMC123), arXiv (2401.12345), OpenAlex (W123), or NCT (NCT12345678).",
    )


def _strip_prefix(text: str, kind: str) -> str:
    lowered = text.lower()
    for prefix in (f"{kind}:", "pmid:", "pmcid:", "doi:", "arxiv:", "openalex:", "nct:", "s2:"):
        if lowered.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def canonical_id(ids: dict[str, str]) -> str:
    for kind in KIND_ORDER:
        value = ids.get(kind)
        if value:
            if kind == "doi":
                return f"doi:{value}"
            if kind == "nct":
                return f"nct:{value}"
            return f"{kind}:{value}"
    return ""


def merge_ids(*mappings: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for mapping in mappings:
        for key, value in (mapping or {}).items():
            if value and not out.get(key):
                out[key] = value
    return out


def arxiv_versionless(value: str) -> str:
    return re.sub(r"v\d+$", "", value, flags=re.IGNORECASE)
