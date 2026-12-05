"""Unified Paper model, conservative cross-source merging, and result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .ids import canonical_id, merge_ids
from .textutil import clean_text, normalize_title, title_similarity, truncate

SOURCE_PRIORITY = {
    "pubmed": 0,
    "europepmc": 1,
    "crossref": 2,
    "arxiv": 3,
    "biorxiv": 4,
    "medrxiv": 5,
    "openalex": 6,
    "semantic": 7,
}

FIELDS = (
    "id", "ids", "title", "authors", "abstract", "journal", "year", "date",
    "type", "volume", "issue", "pages", "url", "pdf_url", "oa", "oa_status",
    "license", "citations", "references_count", "retracted", "source", "score",
    "extra",
)


@dataclass
class Paper:
    ids: dict[str, str] = field(default_factory=dict)
    title: str = ""
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    journal: str = ""
    year: int | None = None
    date: str = ""
    type: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    url: str = ""
    pdf_url: str = ""
    oa: bool | None = None
    oa_status: str = ""
    license: str = ""
    citations: int | None = None
    references_count: int | None = None
    retracted: bool | None = None
    source: list[str] = field(default_factory=list)
    score: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return canonical_id(self.ids)

    def add_source(self, name: str) -> None:
        if name and name not in self.source:
            self.source.append(name)

    def to_dict(self, *, compact: bool = False, fields: Iterable[str] | None = None,
                max_abstract_chars: int | None = None) -> dict[str, Any]:
        authors = [clean_text(a) for a in self.authors if clean_text(a)]
        abstract = clean_text(self.abstract)
        if compact:
            if len(authors) > 6:
                authors = authors[:6] + ["et al."]
            abstract, _ = truncate(abstract, max_abstract_chars or 800)
        elif max_abstract_chars:
            abstract, _ = truncate(abstract, max_abstract_chars)
        data: dict[str, Any] = {
            "id": self.id,
            "ids": {k: v for k, v in self.ids.items() if v},
            "title": clean_text(self.title),
            "authors": authors,
            "abstract": abstract,
            "journal": clean_text(self.journal),
            "year": self.year,
            "date": self.date,
            "type": self.type,
            "volume": self.volume,
            "issue": self.issue,
            "pages": self.pages,
            "url": self.url,
            "pdf_url": self.pdf_url,
            "oa": self.oa,
            "oa_status": self.oa_status,
            "license": self.license,
            "citations": self.citations,
            "references_count": self.references_count,
            "retracted": self.retracted,
            "source": list(self.source),
            "score": round(self.score, 4) if isinstance(self.score, float) else self.score,
        }
        if self.extra and not compact:
            data["extra"] = self.extra
        if fields:
            wanted = set(fields)
            data = {k: v for k, v in data.items() if k in wanted}
        return data


@dataclass
class SourceResult:
    source: str
    records: list[Paper] = field(default_factory=list)
    total: int | None = None
    status: str = "ok"  # ok | empty | error | rate_limit | skipped
    error: str | None = None
    elapsed_ms: int = 0
    note: str | None = None

    def meta(self) -> dict[str, Any]:
        data = {
            "name": self.source,
            "status": self.status,
            "returned": len(self.records),
            "elapsed_ms": self.elapsed_ms,
        }
        if self.total is not None:
            data["total"] = self.total
        if self.error:
            data["error"] = self.error
        if self.note:
            data["note"] = self.note
        return data


@dataclass
class Filters:
    year_from: int | None = None
    year_to: int | None = None
    type: str | None = None
    oa: bool = False
    no_preprints: bool = False
    exclude_retracted: bool = False
    include_retracted: bool = False
    author: str | None = None
    journal: str | None = None
    mesh: str | None = None
    min_citations: int | None = None
    sort: str = "relevance"  # relevance | citations | date
    offset: int = 0
    limit: int = 10

    def accepts(self, paper: Paper) -> bool:
        if self.year_from and paper.year and paper.year < self.year_from:
            return False
        if self.year_to and paper.year and paper.year > self.year_to:
            return False
        if self.oa and paper.oa is False:
            return False
        if self.no_preprints and paper.type in ("preprint", "posted-content"):
            return False
        if self.exclude_retracted and paper.retracted:
            return False
        if self.min_citations is not None and (paper.citations or 0) < self.min_citations:
            return False
        if self.author:
            needle = self.author.casefold()
            if not any(needle in a.casefold() for a in paper.authors):
                return False
        if self.journal:
            needle = self.journal.casefold()
            if needle not in (paper.journal or "").casefold():
                return False
        return True


def _priority(paper: Paper) -> int:
    return min((SOURCE_PRIORITY.get(s, 99) for s in paper.source), default=99)


def _merge_into(target: Paper, other: Paper) -> Paper:
    target.ids = merge_ids(target.ids, other.ids)
    if len(other.title or "") > len(target.title or ""):
        target.title = other.title
    if len(other.authors) > len(target.authors):
        target.authors = list(other.authors)
    if len(other.abstract or "") > len(target.abstract or ""):
        target.abstract = other.abstract
    if not target.journal and other.journal:
        target.journal = other.journal
    if not target.year and other.year:
        target.year = other.year
    if not target.date and other.date:
        target.date = other.date
    if not target.type and other.type:
        target.type = other.type
    for attr in ("volume", "issue", "pages", "url", "pdf_url", "oa_status", "license"):
        if not getattr(target, attr) and getattr(other, attr):
            setattr(target, attr, getattr(other, attr))
    if target.oa is not True and other.oa is True:
        target.oa = True
    elif target.oa is None and other.oa is not None:
        target.oa = other.oa
    if target.citations is None or (other.citations is not None and other.citations > target.citations):
        target.citations = other.citations
    if target.references_count is None or (other.references_count is not None
                                           and other.references_count > target.references_count):
        target.references_count = other.references_count
    if target.retracted is None and other.retracted is not None:
        target.retracted = other.retracted
    if target.score is None or (other.score is not None and other.score > target.score):
        target.score = other.score
    for name in other.source:
        target.add_source(name)
    if other.extra:
        for key, value in other.extra.items():
            if key not in target.extra or not target.extra[key]:
                target.extra[key] = value
    return target


def _conflict(a: Paper, b: Paper) -> bool:
    for key in ("doi", "pmid", "pmcid", "arxiv", "openalex", "semantic"):
        va, vb = a.ids.get(key), b.ids.get(key)
        if va and vb and va.casefold() != vb.casefold():
            return True
    return False


def merge_records(records: list[Paper]) -> list[Paper]:
    """Merge duplicates conservatively.

    Strong IDs are authoritative. Title+year can merge two groups only when no
    identifier of the same type conflicts, so a bad title match cannot swallow a
    different paper.
    """
    groups: list[Paper] = []
    key_to_group: dict[str, int] = {}

    for paper in records:
        keys = [f"{k}:{v}" for k, v in paper.ids.items() if v]
        matches = sorted({key_to_group[k] for k in keys if k in key_to_group})
        if not matches:
            groups.append(paper)
            index = len(groups) - 1
        else:
            index = matches[0]
            for duplicate in matches[1:]:
                _merge_into(groups[index], groups[duplicate])
                groups[duplicate] = None  # type: ignore[arg-type]
                for key, group_index in tuple(key_to_group.items()):
                    if group_index == duplicate:
                        key_to_group[key] = index
            _merge_into(groups[index], paper)
        for key in [f"{k}:{v}" for k, v in groups[index].ids.items() if v]:  # type: ignore[union-attr]
            key_to_group[key] = index

    # Title+year pass over the surviving groups.
    buckets: dict[tuple[str, str], list[int]] = {}
    for index, group in enumerate(groups):
        if group is None or not group.title:
            continue
        year = str(group.year or "")
        if not year:
            continue
        buckets.setdefault((normalize_title(group.title), year), []).append(index)

    for members in buckets.values():
        if len(members) < 2:
            continue
        base_index = members[0]
        for other_index in members[1:]:
            base = groups[base_index]
            other = groups[other_index]
            if base is None or other is None or _conflict(base, other):
                continue
            if title_similarity(base.title, other.title) < 0.9:
                continue
            _merge_into(base, other)
            groups[other_index] = None  # type: ignore[assignment]
            for key, group_index in tuple(key_to_group.items()):
                if group_index == other_index:
                    key_to_group[key] = base_index

    return [g for g in groups if g is not None]


def sort_papers(records: list[Paper], order: str) -> list[Paper]:
    if order == "citations":
        return sorted(records, key=lambda p: (p.citations is None, -(p.citations or 0),
                                              -(p.year or 0)))
    if order == "date":
        return sorted(records, key=lambda p: (p.date or "", p.year or 0), reverse=True)
    return sorted(records, key=lambda p: (-(p.score or 0.0), -(p.citations or 0),
                                          -(p.year or 0)))


def dedupe_summary(before: int, after: int) -> dict[str, int]:
    return {"raw": before, "merged": max(0, before - after), "kept": after}
