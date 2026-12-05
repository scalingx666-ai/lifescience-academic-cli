"""Command handlers. Each returns a process exit code."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import config as config_mod
from .cache import Cache
from .config import Config
from .errors import (PaperError, internal, network, not_found, rate_limit,
                     unsupported, upstream, validation)
from .formats import FORMATS
from .fulltext import (outline as section_outline, parse_jats, pdf_to_sections,
                       select_sections, truncate_sections)
from .http import HttpClient
from .ids import Identifier, parse_identifier
from .models import Filters, Paper, dedupe_summary, merge_records, sort_papers
from .output import emit, paper_next, record_next
from .resolver import convert_ids, resolve_for_fulltext, resolve_many, resolve_one
from .sources import SOURCES, resolve_source_spec, search_source
from .sources import clinicaltrials, crossref, europepmc, icite, mesh, openalex, pubmed, semantic
from .sources import arxiv as arxiv_source
from .sources import unpaywall
from .textutil import html_to_sections, slugify

MAX_BATCH = 20


def _fields(args) -> list[str] | None:
    raw = getattr(args, "fields", None)
    if not raw:
        return None
    return [x.strip() for x in raw.split(",") if x.strip()]


def _limit(args, default: int = 10, maximum: int = 200) -> int:
    value = int(getattr(args, "limit", default) or default)
    if value < 1:
        raise validation("--limit must be >= 1", param="limit")
    return min(value, maximum)


def _year(value: str | None) -> int | None:
    if not value:
        return None
    value = str(value).strip()
    if len(value) >= 4 and value[:4].isdigit():
        return int(value[:4])
    raise validation(f"Invalid year: {value}", param="year", hint="Use YYYY or YYYY-MM-DD.")


def _raw_ids(args) -> list[str]:
    ids = list(getattr(args, "ids", []) or [])
    ids_file = getattr(args, "ids_file", None)
    if ids_file:
        try:
            with open(ids_file, encoding="utf-8") as fh:
                ids.extend(line.strip() for line in fh if line.strip() and not line.startswith("#"))
        except OSError as exc:
            raise validation(f"Cannot read --ids-file: {exc}", param="ids_file") from exc
    use_stdin = ids == ["-"] or (not ids and not ids_file and not sys.stdin.isatty())
    if ids == ["-"]:
        ids = []
    if use_stdin:
        stdin = sys.stdin.read()
        ids.extend(line.strip() for line in stdin.splitlines() if line.strip() and not line.startswith("#"))
    seen = set()
    unique = []
    for raw in ids:
        if raw not in seen:
            seen.add(raw)
            unique.append(raw)
    if len(unique) > MAX_BATCH:
        raise validation(f"At most {MAX_BATCH} identifiers per call", param="ids",
                         hint="Split the batch or use a loop.")
    return unique


def _parse_many(raw_ids: list[str], id_type: str = "auto") -> tuple[list[Identifier], list[dict]]:
    identifiers: list[Identifier] = []
    errors: list[dict] = []
    for raw in raw_ids:
        try:
            identifiers.append(parse_identifier(raw, id_type=id_type))
        except PaperError as exc:
            errors.append({"input": raw, "error": exc.message})
    return identifiers, errors


def _filters_from_args(args) -> Filters:
    year_from = _year(getattr(args, "year_from", None) or getattr(args, "since", None))
    year_to = _year(getattr(args, "year_to", None) or getattr(args, "until", None))
    if year_from and year_to and year_from > year_to:
        raise validation("--year-from cannot be after --year-to", param="year_from")
    return Filters(
        year_from=year_from,
        year_to=year_to,
        type=getattr(args, "type", None),
        oa=bool(getattr(args, "oa", False)),
        no_preprints=bool(getattr(args, "no_preprints", False)),
        exclude_retracted=bool(getattr(args, "exclude_retracted", False)),
        author=getattr(args, "author", None),
        journal=getattr(args, "journal", None),
        mesh=getattr(args, "mesh", None),
        min_citations=getattr(args, "min_citations", None),
        sort=getattr(args, "sort", "relevance") or "relevance",
        offset=max(0, int(getattr(args, "offset", 0) or 0)),
        limit=_limit(args),
    )


def _paper_payload(paper: Paper, args, *, compact: bool = False,
                   max_abstract_chars: int | None = None) -> dict:
    return paper.to_dict(compact=compact, fields=_fields(args),
                         max_abstract_chars=max_abstract_chars)


def _emit(args, data: Any, meta: dict, *, renderer: str = "") -> int:
    emit(data, meta, fmt=getattr(args, "format", "json"),
         pretty=bool(getattr(args, "pretty", False)), fields=_fields(args),
         renderer=renderer)
    return 0


# --------------------------------------------------------------------------- search


def cmd_search(args, cfg: Config, http: HttpClient) -> int:
    query = (args.query or "").strip()
    if not query:
        raise validation("A search query is required", param="query",
                         hint='Example: paper search "CRISPR base editing" --source fast')
    names = resolve_source_spec(args.source)
    filters = _filters_from_args(args)

    started = time.monotonic()
    results = []
    with ThreadPoolExecutor(max_workers=min(6, len(names))) as pool:
        futures = [pool.submit(search_source, name, query, filters, http, cfg) for name in names]
        for future in futures:
            results.append(future.result())

    raw_records: list[Paper] = []
    for result in results:
        if args.max_per_source:
            result.records = result.records[: max(1, args.max_per_source)]
        raw_records.extend(result.records)

    merged = merge_records(raw_records) if not args.no_dedupe else raw_records
    merged = [p for p in merged if filters.accepts(p)]
    merged = sort_papers(merged, filters.sort)
    papers = merged[: filters.limit]

    if not papers and results and all(r.status in ("error", "rate_limit") for r in results):
        if any(r.status == "rate_limit" for r in results):
            raise rate_limit("All requested sources were rate limited",
                             hint="Retry in a few seconds, use --source fast, or configure API keys.")
        raise upstream("All requested sources failed", hint="Run `paper health` to inspect connectivity.")

    data = {
        "query": query,
        "results": [_paper_payload(p, args, compact=not args.full) for p in papers],
    }
    meta = {
        "command": "search",
        "count": len(papers),
        "total_by_source": sum((r.total or 0) for r in results),
        "sources": [r.meta() for r in results],
        "dedupe": dedupe_summary(len(raw_records), len(merged)),
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "next": record_next(papers),
    }
    if any(r.note for r in results):
        meta["notes"] = [{"source": r.source, "note": r.note} for r in results if r.note]
    return _emit(args, data, meta)


# --------------------------------------------------------------------------- get


def cmd_get(args, cfg: Config, http: HttpClient) -> int:
    raw_ids = _raw_ids(args)
    if not raw_ids:
        raise validation("No identifiers provided", param="ids",
                         hint="Example: paper get 10.1038/nature14539 PMID:26017442")
    identifiers, parse_errors = _parse_many(raw_ids, args.id_type)
    if not identifiers and parse_errors:
        raise validation(f"Unrecognized identifier: {parse_errors[0]['input']}", param="ids",
                         hint="Use DOI (10.x/...), PMID (123), PMCID (PMC123), arXiv (2401.12345), OpenAlex (W123), or NCT (NCT12345678).")
    with_values: list[str] = []
    for value in getattr(args, "with_", None) or []:
        with_values.extend(x.strip() for x in str(value).split(",") if x.strip())
    unknown = sorted(set(with_values) - {"oa", "metrics"})
    if unknown:
        raise validation(f"Unknown --with value: {', '.join(unknown)}", param="with",
                         hint="Use `--with oa`, `--with metrics`, or `--with oa,metrics`.")
    with_oa = "oa" in with_values
    with_metrics = "metrics" in with_values
    outcomes = resolve_many(identifiers, http, cfg, with_oa=with_oa, with_metrics=with_metrics)

    results = []
    errors = list(parse_errors)
    for outcome in outcomes:
        if outcome.paper:
            results.append(_paper_payload(outcome.paper, args, compact=False))
        else:
            errors.append({"input": outcome.identifier.raw, "error": outcome.error_message})

    if not results:
        detail = "; ".join(e["error"] for e in errors[:3]) or "not found"
        raise not_found(f"No record found for: {', '.join(raw_ids[:3])}",
                        hint=f"{detail}. Try `paper convert <id>` or `paper search \"<title>\"`.")

    meta = {
        "command": "get",
        "count": len(results),
        "failed": len(errors),
        "next": paper_next(outcomes[0].paper) if outcomes and outcomes[0].paper else [],
    }
    if any(o.errors for o in outcomes):
        meta["warnings"] = [{"input": o.identifier.raw,
                            "warnings": [e.message for e in o.errors]} for o in outcomes if o.errors]
    return _emit(args, {"results": results, "errors": errors}, meta)


# --------------------------------------------------------------------------- fulltext


def _pdf_candidates(paper: Paper) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []

    def add(url: str, source: str) -> None:
        if url and url.startswith(("http://", "https://")) and all(c["url"] != url for c in out):
            out.append({"url": url, "source": source})

    add(paper.pdf_url, "record")
    for loc in paper.extra.get("oa_locations") or []:
        if isinstance(loc, dict):
            add(str(loc.get("pdf_url") or ""), "unpaywall")
    if paper.ids.get("arxiv"):
        add(f"https://arxiv.org/pdf/{paper.ids['arxiv']}", "arxiv")
    if paper.ids.get("pmcid"):
        add(f"https://europepmc.org/articles/{paper.ids['pmcid']}?pdf=render", "europepmc")
    return out


def _fulltext_from_record(paper: Paper, http: HttpClient, cfg: Config,
                          via: str) -> tuple[dict, str] | None:
    attempts = []
    if paper.ids.get("pmcid") and via in ("auto", "pmc"):
        try:
            xml = pubmed.fetch_pmc_xml(paper.ids["pmcid"], http, cfg)
            return parse_jats(xml), "pmc"
        except PaperError as exc:
            attempts.append(f"pmc: {exc.message}")
    if paper.ids.get("pmcid") and via in ("auto", "epmc"):
        try:
            xml, source = europepmc.fulltext_xml(paper, http)
            parsed = parse_jats(xml)
            return parsed, source
        except PaperError as exc:
            attempts.append(f"europepmc: {exc.message}")
    if paper.ids.get("arxiv") and via in ("auto", "arxiv"):
        try:
            html = arxiv_source.fulltext_html(paper, http)
            sections = html_to_sections(html, title=paper.title)
            if sections:
                return {"title": paper.title, "doi": paper.ids.get("doi", ""),
                        "abstract": "", "sections": sections, "references": [],
                        "license": "", "license_type": ""}, "arxiv"
            attempts.append("arxiv: HTML contained no readable sections")
        except PaperError as exc:
            attempts.append(f"arxiv: {exc.message}")
    if via in ("auto", "pdf"):
        for candidate in _pdf_candidates(paper):
            tmp = None
            try:
                fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix="paper-cli-")
                os.close(fd)
                http.download(candidate["url"], tmp, source=candidate["source"])
                with open(tmp, "rb") as fh:
                    if not fh.read(5).startswith(b"%PDF-"):
                        attempts.append(f"{candidate['source']}: not a PDF")
                        continue
                sections = pdf_to_sections(tmp)
                if sections:
                    return {"title": paper.title, "doi": paper.ids.get("doi", ""),
                            "abstract": "", "sections": sections, "references": [],
                            "license": "", "license_type": ""}, f"pdf:{candidate['source']}"
                attempts.append(f"{candidate['source']}: PDF text was empty")
            except PaperError as exc:
                attempts.append(f"{candidate['source']}: {exc.message}")
            finally:
                if tmp:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
    if attempts:
        raise not_found("Full text is not available through legal OA routes",
                        hint="; ".join(attempts[:3]) + ". Try `paper pdf` or `paper get`.")
    return None


def cmd_fulltext(args, cfg: Config, http: HttpClient) -> int:
    identifier = parse_identifier(args.id, id_type=args.id_type)
    paper = resolve_for_fulltext(identifier, http, cfg)
    if not paper:
        raise not_found(f"Cannot resolve {args.id}",
                        hint="Run `paper convert <id>` or `paper get <id>` first.")
    result = _fulltext_from_record(paper, http, cfg, args.via)
    if not result:
        raise not_found("No full text found", hint="Try `paper pdf` or `paper get`.")
    parsed, source = result
    sections = parsed.get("sections") or []
    data: dict[str, Any] = {
        "id": paper.id,
        "ids": paper.ids,
        "title": parsed.get("title") or paper.title,
        "source": source,
        "license": parsed.get("license", ""),
        "outline": section_outline(sections),
        "references_count": len(parsed.get("references") or []),
    }
    if args.outline:
        data["sections"] = []
        data["truncated"] = False
    else:
        selected = select_sections(sections, args.section)
        selected, truncated = truncate_sections(selected, args.max_chars)
        data["sections"] = selected
        data["truncated"] = truncated
        data["chars"] = sum(len(s["text"]) for s in selected)
    meta = {
        "command": "fulltext",
        "count": 1,
        "next": [f"paper fulltext {paper.id} --section {s['path']}" for s in data["outline"][:2]]
                + [f"paper pdf {paper.id}"],
    }
    return _emit(args, data, meta, renderer="fulltext")


# --------------------------------------------------------------------------- pdf


def cmd_pdf(args, cfg: Config, http: HttpClient) -> int:
    identifier = parse_identifier(args.id, id_type=args.id_type)
    outcome = resolve_one(identifier, http, cfg, with_oa=True)
    if not outcome.paper:
        raise not_found(f"Cannot resolve {args.id}")
    paper = outcome.paper
    candidates = _pdf_candidates(paper)
    if not candidates:
        raise not_found("No legal OA PDF found",
                        hint="This paper may be paywalled. Use `paper fulltext` for PMC/arXiv, or `paper get` for metadata.")
    if args.dry_run:
        return _emit(args, {"id": paper.id, "candidates": candidates},
                     {"command": "pdf", "dry_run": True, "count": len(candidates)})
    out = Path(args.out).expanduser() if args.out else Path("papers") / f"{slugify(paper.title)}.pdf"
    errors = []
    for candidate in candidates:
        try:
            info = http.download(candidate["url"], out, max_bytes=args.max_bytes,
                                 source=candidate["source"])
            with open(out, "rb") as fh:
                if not fh.read(5).startswith(b"%PDF-"):
                    out.unlink(missing_ok=True)
                    errors.append(f"{candidate['source']}: downloaded content is not a PDF")
                    continue
            data = {"id": paper.id, "path": info["path"], "bytes": info["bytes"],
                    "sha256": info["sha256"], "url": info["url"],
                    "source": candidate["source"], "title": paper.title}
            return _emit(args, data, {"command": "pdf", "count": 1,
                                      "next": [f"paper fulltext {paper.id}"]})
        except PaperError as exc:
            errors.append(f"{candidate['source']}: {exc.message}")
    raise not_found("No downloadable OA PDF", hint="; ".join(errors[:3]) or "All candidates failed.")


# --------------------------------------------------------------------------- relations


def _relation_provider(paper: Paper, kind: str, requested: str) -> str:
    if requested != "auto":
        return requested
    if kind == "similar":
        return "openalex" if paper.ids.get("openalex") or paper.ids.get("doi") else "semantic"
    if paper.ids.get("pmid"):
        return "europepmc"
    if paper.ids.get("openalex"):
        return "openalex"
    if kind == "references" and paper.ids.get("doi"):
        return "crossref"
    if paper.ids.get("semantic"):
        return "semantic"
    return "openalex"


def _fetch_relation(provider: str, kind: str, paper: Paper, args, http: HttpClient,
                    cfg: Config) -> list[Paper]:
    limit = _limit(args, default=20, maximum=200)
    offset = max(0, int(getattr(args, "offset", 0) or 0))
    if provider == "europepmc":
        if kind == "similar":
            raise unsupported("Europe PMC has no similar-paper endpoint", source="europepmc")
        if not paper.ids.get("pmid"):
            raise unsupported("Europe PMC relations need a PMID", source="europepmc")
        fn = europepmc.citations if kind == "citations" else europepmc.references
        return fn(paper, limit, http, cfg)
    if provider == "openalex":
        if kind == "similar":
            return openalex.similar(paper, limit, http, cfg)
        fn = openalex.citations if kind == "citations" else openalex.references
        if kind == "citations":
            return fn(paper, limit, offset, http, cfg)
        return fn(paper, limit, http, cfg)
    if provider == "crossref":
        if kind != "references":
            raise unsupported("Crossref only provides reference lists", source="crossref")
        return crossref.references(paper, limit, http, cfg)
    if provider == "semantic":
        fn = semantic.citations if kind == "citations" else (
            semantic.references if kind == "references" else semantic.similar)
        return fn(paper, limit, http, cfg)
    raise validation(f"Unknown provider: {provider}", param="provider")


def _relation_command(args, cfg: Config, http: HttpClient, kind: str) -> int:
    identifier = parse_identifier(args.id, id_type=args.id_type)
    outcome = resolve_one(identifier, http, cfg)
    if not outcome.paper:
        raise not_found(f"Cannot resolve {args.id}")
    paper = outcome.paper
    providers = [_relation_provider(paper, kind, args.provider)]
    if args.provider == "auto":
        fallback = "openalex" if paper.ids.get("openalex") else "semantic"
        if fallback not in providers:
            providers.append(fallback)

    records: list[Paper] = []
    used = providers[0]
    errors = []
    for provider in providers:
        try:
            records = _fetch_relation(provider, kind, paper, args, http, cfg)
            used = provider
            if records:
                break
        except PaperError as exc:
            errors.append(f"{provider}: {exc.message}")
            continue
    if not records and errors:
        raise upstream("Could not fetch relations", hint="; ".join(errors[:3]))

    if args.sort == "citations":
        records = sorted(records, key=lambda p: -(p.citations or 0))
    elif args.sort == "date":
        records = sorted(records, key=lambda p: (p.date or "", p.year or 0), reverse=True)

    if args.no_resolve:
        payload = [{"id": p.id, "ids": p.ids} for p in records]
    else:
        payload = [p.to_dict(compact=True, fields=_fields(args)) for p in records]
    data = {
        "id": paper.id,
        "relation": kind,
        "direction": "cited_by" if kind == "citations" else ("cites" if kind == "references" else "related"),
        "provider": used,
        "results": payload,
    }
    meta = {"command": kind, "count": len(payload), "next": record_next(records)}
    if errors:
        meta["gaps"] = errors
    return _emit(args, data, meta)


def cmd_citations(args, cfg: Config, http: HttpClient) -> int:
    return _relation_command(args, cfg, http, "citations")


def cmd_references(args, cfg: Config, http: HttpClient) -> int:
    return _relation_command(args, cfg, http, "references")


def cmd_similar(args, cfg: Config, http: HttpClient) -> int:
    return _relation_command(args, cfg, http, "similar")


# --------------------------------------------------------------------------- metrics / verify


def cmd_metrics(args, cfg: Config, http: HttpClient) -> int:
    identifier = parse_identifier(args.id, id_type=args.id_type)
    outcome = resolve_one(identifier, http, cfg, with_metrics=True)
    if not outcome.paper:
        raise not_found(f"Cannot resolve {args.id}")
    paper = outcome.paper
    metrics = paper.extra.get("metrics") or {}
    if not metrics and paper.ids.get("pmid"):
        metrics = icite.fetch([paper.ids["pmid"]], http, cfg).get(paper.ids["pmid"]) or {}
    if not metrics and paper.citations is None:
        raise not_found("No citation metrics available", hint="Try a paper indexed in PubMed or OpenAlex.")
    data = {
        "id": paper.id,
        "pmid": paper.ids.get("pmid", ""),
        "source": "icite" if metrics.get("pmid") else "openalex",
        "citation_count": metrics.get("citation_count", paper.citations),
        "relative_citation_ratio": metrics.get("relative_citation_ratio"),
        "nih_percentile": metrics.get("nih_percentile"),
        "year": metrics.get("year", paper.year),
        "title": paper.title,
    }
    return _emit(args, data, {"command": "metrics", "count": 1})


def _match_title(expected: str, actual: str) -> bool:
    from .textutil import title_similarity

    return title_similarity(expected, actual) >= 0.86


def cmd_verify(args, cfg: Config, http: HttpClient) -> int:
    raw_id = args.id or args.doi or args.pmid
    if not raw_id:
        if args.title:
            return _emit(args, {
                "input": args.title, "status": "manual_needed",
                "fields": [], "resolved": None,
                "note": "No strong identifier supplied; resolve with `paper search` first.",
            }, {"command": "verify", "count": 0})
        raise validation("Provide an identifier (or --doi/--pmid) to verify",
                         param="id", hint="Example: paper verify 10.1038/nature14539 --title \"Deep learning\" --year 2015")
    identifier = parse_identifier(raw_id, id_type="auto")
    outcome = resolve_one(identifier, http, cfg)
    if not outcome.paper:
        return _emit(args, {"input": raw_id, "status": "not_found", "fields": [], "resolved": None},
                     {"command": "verify", "count": 0})
    paper = outcome.paper
    checks = []
    if args.title:
        checks.append({"field": "title", "expected": args.title, "actual": paper.title,
                       "status": "verified" if _match_title(args.title, paper.title) else "mismatch"})
    if args.year:
        checks.append({"field": "year", "expected": args.year, "actual": paper.year,
                       "status": "verified" if paper.year == args.year else "mismatch"})
    if args.author:
        from .textutil import surname

        needle = surname(args.author)
        hit = any(surname(a) == needle or needle in a.casefold() for a in paper.authors)
        checks.append({"field": "author", "expected": args.author,
                       "actual": paper.authors[:5], "status": "verified" if hit else "mismatch"})
    if args.journal:
        from .textutil import normalize_journal

        expected = normalize_journal(args.journal)
        actual = normalize_journal(paper.journal)
        hit = bool(expected and actual and (expected in actual or actual in expected))
        checks.append({"field": "journal", "expected": args.journal, "actual": paper.journal,
                       "status": "verified" if hit else "mismatch"})
    if args.doi:
        checks.append({"field": "doi", "expected": args.doi.lower(),
                       "actual": paper.ids.get("doi", ""),
                       "status": "verified" if paper.ids.get("doi", "").lower() == args.doi.lower() else "mismatch"})
    if args.pmid:
        checks.append({"field": "pmid", "expected": str(args.pmid),
                       "actual": paper.ids.get("pmid", ""),
                       "status": "verified" if paper.ids.get("pmid") == str(args.pmid) else "mismatch"})

    status = "verified" if all(c["status"] == "verified" for c in checks) else "mismatch"
    data = {"input": raw_id, "status": status, "fields": checks,
            "resolved": {"id": paper.id, "title": paper.title, "year": paper.year,
                         "ids": paper.ids}}
    return _emit(args, data, {"command": "verify", "count": 1, "next": paper_next(paper)})


# --------------------------------------------------------------------------- export / convert


def cmd_export(args, cfg: Config, http: HttpClient) -> int:
    style = (args.style or "bibtex").lower()
    if style not in FORMATS:
        raise validation(f"Unknown export style: {style}", param="style",
                         hint="Choose bibtex, ris, csl-json, or nbib.")
    raw_ids = _raw_ids(args)
    if not raw_ids:
        raise validation("No identifiers provided", param="ids",
                         hint="Example: paper export PMID:26017442 --style bibtex")
    identifiers, parse_errors = _parse_many(raw_ids)
    outcomes = resolve_many(identifiers, http, cfg)
    papers = [o.paper for o in outcomes if o.paper]
    failed = list(parse_errors) + [{"input": o.identifier.raw, "error": o.error_message}
                                   for o in outcomes if not o.paper]
    if not papers:
        raise not_found("No records could be resolved for export", hint="; ".join(
            x["error"] for x in failed[:3]))

    formatter = FORMATS[style][1]
    if style == "csl-json":
        content = json.dumps([formatter(p) for p in papers], ensure_ascii=False, indent=2)
    elif style == "bibtex":
        content = "\n\n".join(formatter(p) for p in papers)
    else:
        content = "\n\n".join(formatter(p).rstrip() for p in papers) + "\n"

    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp, out)
        data = {"style": style, "count": len(papers), "path": str(out), "failed": failed}
    else:
        data = {"style": style, "count": len(papers), "content": content, "failed": failed}
    return _emit(args, data, {"command": "export", "count": len(papers),
                              "failed": len(failed)})


def cmd_convert(args, cfg: Config, http: HttpClient) -> int:
    raw_ids = _raw_ids(args)
    if not raw_ids:
        raise validation("No identifiers provided", param="ids")
    identifiers, parse_errors = _parse_many(raw_ids)
    with ThreadPoolExecutor(max_workers=min(6, len(identifiers) or 1)) as pool:
        results = list(pool.map(lambda ident: convert_ids(ident, http, cfg), identifiers))
    if parse_errors:
        results.extend({"input": e["input"], "status": "invalid", "ids": {},
                        "error": e["error"]} for e in parse_errors)
    found = sum(1 for r in results if r.get("status") == "ok")
    if not found:
        raise not_found("No identifiers could be converted",
                        hint="Check the ID format; `paper convert` does not do title lookup.")
    return _emit(args, {"results": results},
                 {"command": "convert", "count": found, "failed": len(results) - found})


# --------------------------------------------------------------------------- mesh / trials


def cmd_mesh(args, cfg: Config, http: HttpClient) -> int:
    if args.id:
        results = mesh.summary([args.id], http, cfg)
    elif args.term:
        results = mesh.lookup(args.term, _limit(args, default=10, maximum=50), http, cfg)
    else:
        raise validation("Provide a MeSH term or --id", param="term",
                         hint='Example: paper mesh "diabetes mellitus"')
    return _emit(args, {"results": results},
                 {"command": "mesh", "count": len(results)})


def cmd_trial_search(args, cfg: Config, http: HttpClient) -> int:
    result = clinicaltrials.search(
        args.query or "", http, cfg, cond=args.cond, intr=args.intr,
        status=args.status, phase=args.phase, sponsor=args.sponsor,
        limit=_limit(args, default=10, maximum=200), offset=max(0, int(args.offset or 0)),
    )
    if result.get("error") and not result.get("results"):
        raise upstream(f"ClinicalTrials.gov failed: {result['error']}", source="clinicaltrials")
    data = {"query": args.query or args.cond or args.intr or "", "results": result.get("results", [])}
    return _emit(args, data, {"command": "trial search", "count": len(data["results"]),
                              "total": result.get("total"),
                              "next": [f"paper trial get {r['nct']}" for r in data["results"][:2]]},
                 renderer="trials")


def cmd_trial_get(args, cfg: Config, http: HttpClient) -> int:
    nct = args.nct.upper()
    if not nct.startswith("NCT"):
        nct = "NCT" + nct
    record = clinicaltrials.get(nct, http, cfg)
    if not record:
        raise not_found(f"Trial not found: {nct}")
    return _emit(args, {"results": [record]}, {"command": "trial get", "count": 1}, renderer="trials")


# --------------------------------------------------------------------------- discovery / config


def cmd_sources(args, cfg: Config, http: HttpClient) -> int:
    rows = []
    for name, meta in SOURCES.items():
        rows.append({
            "name": name,
            "capabilities": meta["capabilities"],
            "auth": meta["auth"],
            "rate_limit": meta["rate"],
            "coverage": meta["coverage"],
        })
    return _emit(args, {"results": rows}, {"command": "sources", "count": len(rows)})


def _probe(name: str, http: HttpClient, cfg: Config) -> dict:
    probe = {"cache_ttl": 0, "timeout": min(float(cfg.timeout), 15.0), "retries": 0}
    checks = {
        "pubmed": lambda: http.get_json("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                                        params={"db": "pubmed", "term": "CRISPR", "retmax": 1,
                                                "retmode": "json"}, source="pubmed", **probe),
        "europepmc": lambda: http.get_json("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                                           params={"query": "CRISPR", "format": "json",
                                                   "pageSize": 1}, source="europepmc", **probe),
        "arxiv": lambda: http.request("https://export.arxiv.org/api/query",
                                      params={"search_query": "all:CRISPR", "max_results": 1},
                                      accept="application/atom+xml", source="arxiv", **probe),
        "openalex": lambda: http.get_json("https://api.openalex.org/works",
                                          params={"search": "CRISPR", "per-page": 1},
                                          source="openalex", **probe),
        "crossref": lambda: http.get_json("https://api.crossref.org/works",
                                          params={"query": "CRISPR", "rows": 1}, source="crossref", **probe),
        "semantic": lambda: http.get_json("https://api.semanticscholar.org/graph/v1/paper/search",
                                          params={"query": "CRISPR", "limit": 1, "fields": "title"},
                                          source="semantic", **probe),
        "biorxiv": lambda: http.get_json("https://api.biorxiv.org/details/biorxiv/10.1101/2020.01.01.892612",
                                         source="biorxiv", **probe),
        "medrxiv": lambda: http.get_json("https://api.biorxiv.org/details/medrxiv/10.1101/2020.02.07.20021154",
                                         source="medrxiv", **probe),
        "icite": lambda: http.get_json("https://icite.od.nih.gov/api/pubs",
                                       params={"pmids": "26017442", "fl": "pmid"},
                                       source="icite", **probe),
        "clinicaltrials": lambda: http.get_json("https://clinicaltrials.gov/api/v2/studies",
                                                params={"query.term": "melanoma", "pageSize": 1},
                                                source="clinicaltrials", **probe),
        "mesh": lambda: http.get_json("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                                      params={"db": "mesh", "term": "heart", "retmax": 1,
                                              "retmode": "json"}, source="pubmed", **probe),
    }
    started = time.monotonic()
    if name == "unpaywall" and not (cfg.unpaywall_email or cfg.email):
        return {"name": name, "status": "skipped", "latency_ms": 0,
                "detail": "set PAPER_CLI_EMAIL to test"}
    fn = checks.get(name)
    if not fn:
        return {"name": name, "status": "skipped", "latency_ms": 0, "detail": "no probe"}
    try:
        fn()
        return {"name": name, "status": "ok", "latency_ms": int((time.monotonic() - started) * 1000)}
    except PaperError as exc:
        status = "degraded" if exc.type == "rate_limit" else "down"
        return {"name": name, "status": status,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "detail": exc.message}
    except Exception as exc:  # health must never throw
        return {"name": name, "status": "down",
                "latency_ms": int((time.monotonic() - started) * 1000),
                "detail": f"{type(exc).__name__}: {exc}"}


def cmd_health(args, cfg: Config, http: HttpClient) -> int:
    names = list(SOURCES)
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        results = list(pool.map(lambda n: _probe(n, http, cfg), names))
    summary = {
        "ok": sum(1 for r in results if r["status"] == "ok"),
        "degraded": sum(1 for r in results if r["status"] == "degraded"),
        "down": sum(1 for r in results if r["status"] == "down"),
        "skipped": sum(1 for r in results if r["status"] == "skipped"),
    }
    return _emit(args, {"results": results}, {"command": "health", **summary})


def cmd_cache(args, cfg: Config, http: HttpClient) -> int:
    cache = Cache(cfg)
    if args.action == "clear":
        removed = cache.clear()
        return _emit(args, {"removed": removed, "dir": str(cache.root)},
                     {"command": "cache clear"})
    stats = cache.stats()
    return _emit(args, stats, {"command": "cache stats"})


def cmd_config(args, cfg: Config, http: HttpClient) -> int:
    if args.action == "init":
        try:
            path = config_mod.write_template(force=args.force)
        except FileExistsError as exc:
            raise validation(f"Config already exists: {exc}", param="config",
                             hint="Use `paper config init --force` to overwrite.") from exc
        return _emit(args, {"path": str(path), "next": "edit it and set PAPER_CLI_EMAIL"},
                     {"command": "config init"})
    return _emit(args, cfg.masked(), {"command": "config show"})


def cmd_skill(args, cfg: Config, http: HttpClient) -> int:
    candidates = []
    if os.environ.get("PAPER_CLI_SKILL"):
        candidates.append(Path(os.environ["PAPER_CLI_SKILL"]))
    here = Path(__file__).resolve()
    candidates += [here.parent / "SKILL.md", here.parents[2] / "SKILL.md",
                   here.parents[1] / "SKILL.md"]
    for path in candidates:
        if path.is_file():
            if args.path:
                return _emit(args, {"path": str(path)}, {"command": "skill"})
            return _emit(args, {"path": str(path), "content": path.read_text(encoding="utf-8")},
                         {"command": "skill"})
    raise not_found("SKILL.md not found", hint="Set PAPER_CLI_SKILL to a SKILL.md path.")
