"""BibTeX / RIS / CSL-JSON / NBIB serializers for resolved papers."""

from __future__ import annotations

import re
from typing import Any

from .models import Paper
from .textutil import clean_text

_BIB_SPECIAL = re.compile(r"([&%$#_])")


def _bib_escape(text: str) -> str:
    return _BIB_SPECIAL.sub(r"\\\1", text).replace("{", "\\{").replace("}", "\\}")


def _split_name(name: str) -> tuple[str, str]:
    text = clean_text(name)
    if not text:
        return "", ""
    if "," in text:
        family, given = text.split(",", 1)
        return family.strip(), given.strip()
    parts = text.split()
    if len(parts) == 1:
        return parts[0], ""
    return parts[-1], " ".join(parts[:-1])


def bibtex_key(paper: Paper) -> str:
    surname = _split_name(paper.authors[0])[0] if paper.authors else "anon"
    surname = re.sub(r"[^A-Za-z0-9]", "", surname).lower() or "anon"
    year = str(paper.year or "nd")
    word = ""
    for token in re.findall(r"[A-Za-z0-9]+", paper.title):
        if token.lower() not in {"a", "an", "the", "of", "on", "in", "for", "and", "to", "with"}:
            word = token.lower()
            break
    return f"{surname}{year}{word}"


def to_bibtex(paper: Paper, *, include_abstract: bool = False) -> str:
    entry = "misc" if paper.type in ("preprint", "dataset", "book") else "article"
    fields: list[tuple[str, str]] = []
    fields.append(("title", "{" + _bib_escape(clean_text(paper.title)) + "}"))
    if paper.authors:
        fields.append(("author", " and ".join(_bib_escape(a) for a in paper.authors)))
    if paper.journal:
        fields.append(("journal" if entry == "article" else "howpublished",
                       _bib_escape(paper.journal)))
    if paper.year:
        fields.append(("year", str(paper.year)))
    if paper.volume:
        fields.append(("volume", paper.volume))
    if paper.issue:
        fields.append(("number", paper.issue))
    if paper.pages:
        fields.append(("pages", paper.pages.replace("–", "--")))
    if paper.ids.get("doi"):
        fields.append(("doi", paper.ids["doi"]))
    if paper.url:
        fields.append(("url", paper.url))
    if paper.ids.get("arxiv"):
        fields.append(("eprint", paper.ids["arxiv"]))
        fields.append(("archivePrefix", "arXiv"))
    if include_abstract and paper.abstract:
        fields.append(("abstract", _bib_escape(clean_text(paper.abstract))))
    body = ",\n".join(f"  {key} = {{{value}}}" if key != "title" else f"  {key} = {value}"
                      for key, value in fields)
    return f"@{entry}{{{bibtex_key(paper)},\n{body}\n}}"


def to_ris(paper: Paper) -> str:
    lines = ["TY  - " + ("UNPB" if paper.type == "preprint" else "JOUR")]
    lines.append("TI  - " + clean_text(paper.title))
    for author in paper.authors:
        lines.append("AU  - " + clean_text(author))
    if paper.journal:
        lines.append("JO  - " + clean_text(paper.journal))
    if paper.year:
        lines.append("PY  - " + str(paper.year))
    if paper.date:
        lines.append("DA  - " + paper.date)
    if paper.volume:
        lines.append("VL  - " + paper.volume)
    if paper.issue:
        lines.append("IS  - " + paper.issue)
    if paper.pages:
        normalized = paper.pages.replace("–", "-")
        if "-" in normalized:
            start, _, end = normalized.partition("-")
            lines.append("SP  - " + start)
            lines.append("EP  - " + end)
        else:
            lines.append("SP  - " + normalized)
    if paper.ids.get("doi"):
        lines.append("DO  - " + paper.ids["doi"])
    if paper.url:
        lines.append("UR  - " + paper.url)
    if paper.abstract:
        lines.append("AB  - " + clean_text(paper.abstract))
    if paper.ids.get("pmid"):
        lines.append("AN  - " + paper.ids["pmid"])
    lines.append("ER  - ")
    return "\n".join(lines)


def to_csl_json(paper: Paper) -> dict[str, Any]:
    type_map = {
        "review": "article-journal",
        "article": "article-journal",
        "preprint": "article",
        "book": "book",
        "book-chapter": "chapter",
        "dataset": "dataset",
    }
    data: dict[str, Any] = {
        "id": paper.id or bibtex_key(paper),
        "type": type_map.get(paper.type, "article"),
        "title": clean_text(paper.title),
        "author": [{"family": family, "given": given}
                   for family, given in (_split_name(a) for a in paper.authors) if family],
        "issued": {"date-parts": [[paper.year]]} if paper.year else {},
    }
    if paper.journal:
        data["container-title"] = clean_text(paper.journal)
    if paper.volume:
        data["volume"] = paper.volume
    if paper.issue:
        data["issue"] = paper.issue
    if paper.pages:
        data["page"] = paper.pages.replace("–", "-")
    if paper.ids.get("doi"):
        data["DOI"] = paper.ids["doi"]
    if paper.url:
        data["URL"] = paper.url
    if paper.abstract:
        data["abstract"] = clean_text(paper.abstract)
    return data


def to_nbib(paper: Paper) -> str:
    lines = []
    if paper.ids.get("pmid"):
        lines.append("PMID- " + paper.ids["pmid"])
    lines.append("TI  - " + clean_text(paper.title))
    if paper.abstract:
        lines.append("AB  - " + clean_text(paper.abstract))
    for author in paper.authors:
        family, given = _split_name(author)
        initials = "".join(part[0] for part in given.split() if part)[:4]
        lines.append("AU  - " + (f"{family} {initials}".strip() if family else given))
    if paper.date:
        lines.append("DP  - " + paper.date)
    elif paper.year:
        lines.append("DP  - " + str(paper.year))
    if paper.journal:
        lines.append("SO  - " + clean_text(paper.journal))
    if paper.volume:
        lines.append("VI  - " + paper.volume)
    if paper.issue:
        lines.append("IP  - " + paper.issue)
    if paper.pages:
        lines.append("PG  - " + paper.pages.replace("–", "-"))
    if paper.ids.get("doi"):
        lines.append("DOI - " + paper.ids["doi"])
    if paper.ids.get("pmcid"):
        lines.append("PMC - " + paper.ids["pmcid"])
    lines.append("")
    return "\n".join(lines)


FORMATS = {
    "bibtex": ("bib", lambda p: to_bibtex(p)),
    "ris": ("ris", lambda p: to_ris(p)),
    "csl-json": ("json", lambda p: to_csl_json(p)),
    "nbib": ("nbib", lambda p: to_nbib(p)),
}
