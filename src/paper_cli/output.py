"""Output envelope and human renderers. JSON is the primary contract."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any, Iterable

from .models import Paper

MAX_NEXT = 4


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def dumps(value: Any, *, pretty: bool) -> str:
    if pretty:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def success_envelope(data: Any, meta: dict | None = None) -> dict:
    return {"ok": True, "data": data, "meta": meta or {}}


def project(record: dict, fields: Iterable[str] | None) -> dict:
    if not fields:
        return record
    wanted = set(fields)
    return {k: v for k, v in record.items() if k in wanted}


def paper_next(paper: Paper, *, fulltext: bool = True) -> list[str]:
    out = []
    pid = paper.id
    if not pid:
        return out
    out.append(f"paper get {pid}")
    if fulltext and (paper.ids.get("pmcid") or paper.ids.get("arxiv") or paper.oa):
        out.append(f"paper fulltext {pid}")
    if paper.ids.get("pmid") or paper.ids.get("openalex"):
        out.append(f"paper citations {pid} --limit 10")
    out.append(f"paper export {pid} --style bibtex")
    return out[:MAX_NEXT]


def record_next(records: list[Paper]) -> list[str]:
    if not records:
        return []
    first = records[0].id
    if not first:
        return []
    return [f"paper get {first}", f"paper fulltext {first}", f"paper citations {first} --limit 10"][:MAX_NEXT]


def emit(data: Any, meta: dict | None, *, fmt: str = "json", pretty: bool = False,
         fields: Iterable[str] | None = None, renderer: str = "") -> None:
    meta = dict(meta or {})
    meta.setdefault("fetched_at", now_iso())
    if fmt == "json":
        print(dumps(success_envelope(data, meta), pretty=pretty))
        return
    if fmt == "ndjson":
        items = data.get("results") if isinstance(data, dict) and "results" in data else data
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and fields:
                    item = project(item, fields)
                print(dumps(item, pretty=False))
            print(dumps({"_meta": meta}, pretty=False))
        else:
            print(dumps(data, pretty=False))
        return
    text = render(data, meta, fmt=fmt, renderer=renderer)
    print(text)


def _short(value: Any, limit: int = 160) -> str:
    if isinstance(value, (list, tuple)):
        text = ", ".join(str(v) for v in value)
    elif isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def render_generic_md(data: Any) -> str:
    """Fallback Markdown for non-paper records (sources, health, mesh, cache...)."""
    lines: list[str] = []
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        for i, item in enumerate(data["results"], 1):
            if not isinstance(item, dict):
                lines.append(f"{i}. {_short(item)}")
                continue
            lines.append(f"{i}. " + " · ".join(f"{k}: {_short(v)}" for k, v in item.items()))
            lines.append("")
    elif isinstance(data, dict):
        for key, value in data.items():
            lines.append(f"- **{key}**: {_short(value, 300)}")
    else:
        lines.append(_short(data, 2000))
    return "\n".join(lines).rstrip()


def render(data: Any, meta: dict, *, fmt: str, renderer: str) -> str:
    if renderer == "fulltext" and isinstance(data, dict):
        return render_fulltext_md(data)
    if renderer == "trials" and isinstance(data, dict):
        return render_trials_md(data)
    if renderer == "paper" and isinstance(data, dict):
        return render_paper_md(data)
    if isinstance(data, dict) and "results" in data:
        results = data.get("results") or []
        first = results[0] if results and isinstance(results[0], dict) else None
        if first is not None and "title" not in first and "id" not in first:
            return render_generic_md(data)
        return render_list_md(data, meta)
    if isinstance(data, dict):
        if "title" in data or "id" in data:
            return render_paper_md(data)
        return render_generic_md(data)
    return dumps(data, pretty=True)


def render_paper_md(paper: dict, *, index: int | None = None) -> str:
    title = paper.get("title") or "(untitled)"
    head = f"{index}. {title}" if index else f"# {title}"
    ids = paper.get("ids") or {}
    lines = [head, ""]
    if paper.get("authors"):
        lines.append(", ".join(paper["authors"]))
    meta_bits = []
    if paper.get("journal"):
        meta_bits.append(str(paper["journal"]))
    if paper.get("year"):
        meta_bits.append(str(paper["year"]))
    if paper.get("type"):
        meta_bits.append(str(paper["type"]))
    if meta_bits:
        lines.append(" · ".join(meta_bits))
    id_bits = [f"{k}: `{v}`" for k, v in ids.items() if v]
    if id_bits:
        lines.append(" · ".join(id_bits))
    flags = []
    if paper.get("oa"):
        flags.append("OA" + (f" ({paper.get('oa_status')})" if paper.get("oa_status") else ""))
    if paper.get("citations") is not None:
        flags.append(f"{paper['citations']} citations")
    if paper.get("retracted"):
        flags.append("RETRACTED")
    if flags:
        lines.append(" · ".join(flags))
    if paper.get("abstract"):
        lines += ["", str(paper["abstract"])]
    if paper.get("url"):
        lines += ["", str(paper["url"])]
    return "\n".join(lines)


def render_list_md(data: dict, meta: dict) -> str:
    results = data.get("results") or []
    lines = []
    if data.get("query"):
        lines.append(f"# Results for “{data['query']}”")
        lines.append("")
    sources = meta.get("sources") or []
    if sources:
        bits = ", ".join(f"{s['name']}: {s.get('returned', 0)}"
                         + (f" ({s.get('status')})" if s.get("status") != "ok" else "")
                         for s in sources)
        lines.append(f"_{bits}_")
        lines.append("")
    for i, paper in enumerate(results, 1):
        lines.append(render_paper_md(paper, index=i))
        lines.append("")
    if not results:
        lines.append("No results.")
    return "\n".join(lines).rstrip()


def render_fulltext_md(data: dict) -> str:
    lines = [f"# {data.get('title') or 'Full text'}", ""]
    if data.get("source"):
        lines.append(f"_via {data['source']}_")
        lines.append("")
    for section in data.get("sections") or []:
        label = section.get("path") or ""
        heading = section.get("heading") or "Section"
        lines.append(f"## {label + ' ' if label and label != '0' else ''}{heading}".strip())
        lines.append("")
        lines.append(section.get("text") or "")
        lines.append("")
    if data.get("truncated"):
        lines.append("_Truncated to the requested character budget._")
    return "\n".join(lines).rstrip()


def render_trials_md(data: dict) -> str:
    results = data.get("results") or []
    lines = []
    if data.get("query"):
        lines += [f"# Trials for “{data['query']}”", ""]
    for trial in results:
        lines.append(f"## {trial.get('nct') or trial.get('id')} — {trial.get('title') or ''}")
        lines.append("")
        bits = [str(trial.get("status") or ""), ", ".join(trial.get("phases") or []),
                str(trial.get("type") or "")]
        lines.append(" · ".join(b for b in bits if b))
        if trial.get("conditions"):
            lines.append("Conditions: " + ", ".join(trial["conditions"]))
        if trial.get("interventions"):
            lines.append("Interventions: " + "; ".join(trial["interventions"]))
        if trial.get("sponsor"):
            lines.append("Sponsor: " + str(trial["sponsor"]))
        if trial.get("enrollment"):
            lines.append("Enrollment: " + str(trial["enrollment"]))
        lines.append("")
    if not results:
        lines.append("No trials found.")
    return "\n".join(lines).rstrip()


def emit_error(err, *, pretty: bool = False) -> int:
    payload = err.to_dict()
    print(dumps(payload, pretty=pretty), file=sys.stderr)
    return err.exit_code
