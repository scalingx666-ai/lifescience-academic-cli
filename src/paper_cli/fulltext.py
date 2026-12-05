"""JATS/PMC XML → sections, section selection, and optional PDF text."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from .errors import config_error, validation
from .textutil import clean_text, truncate

_WS = re.compile(r"\s+")


def _text(elem: ET.Element | None) -> str:
    if elem is None:
        return ""
    return clean_text("".join(elem.itertext()))


def _direct_title(elem: ET.Element) -> str:
    for child in elem:
        if child.tag == "title":
            return _text(child)
    return ""


def _collect_paragraphs(elem: ET.Element, *, skip_sections: bool = True) -> list[str]:
    parts: list[str] = []
    for child in elem:
        tag = child.tag
        if tag == "title":
            continue
        if tag == "sec" and skip_sections:
            continue
        if tag == "p":
            text = _text(child)
            if text:
                parts.append(text)
        elif tag == "list":
            for item in child.findall("list-item"):
                text = _text(item)
                if text:
                    parts.append("• " + text)
        elif tag == "table-wrap":
            label = _text(child.find("label"))
            caption = _text(child.find("caption"))
            if label or caption:
                parts.append(("[Table] " + " ".join(x for x in (label, caption) if x)).strip())
        elif tag == "fig":
            label = _text(child.find("label"))
            caption = _text(child.find("caption"))
            if label or caption:
                parts.append(("[Figure] " + " ".join(x for x in (label, caption) if x)).strip())
        elif tag == "disp-formula":
            parts.append("[formula]")
        elif tag in ("boxed-text", "statement", "supplementary-material"):
            text = _text(child)
            if text:
                parts.append(text)
        elif tag == "p" or tag == "div":
            text = _text(child)
            if text:
                parts.append(text)
    return parts


def parse_jats(xml_text: str | bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        from .errors import upstream

        raise upstream("Full-text XML is malformed", hint="Retry with --no-cache.") from exc
    if root.tag == "article":
        article = root
    else:
        found = root.find(".//article")
        article = found if found is not None else root
    front = article.find("front")
    if front is None:
        front = ET.Element("front")
    meta = front.find("article-meta")
    if meta is None:
        meta = ET.Element("article-meta")
    title = _text(meta.find("title-group/article-title"))
    doi = ""
    for aid in meta.findall("article-id"):
        if aid.attrib.get("pub-id-type") == "doi" and aid.text:
            doi = aid.text.strip().lower()
            break

    abstract_parts = []
    abstract = meta.find("abstract")
    if abstract is not None:
        abstract_parts = _collect_paragraphs(abstract)
        if not abstract_parts:
            text = _text(abstract)
            if text:
                abstract_parts = [text]

    sections: list[dict[str, Any]] = []
    if abstract_parts:
        sections.append({"path": "0", "heading": "Abstract",
                         "text": "\n\n".join(abstract_parts)})

    body = article.find("body")
    if body is not None:
        loose = _collect_paragraphs(body)
        if loose:
            sections.append({"path": "1", "heading": "Body", "text": "\n\n".join(loose)})

        def walk(sec: ET.Element, path: str) -> None:
            heading = _direct_title(sec) or "Section"
            paras = _collect_paragraphs(sec)
            if paras:
                sections.append({"path": path, "heading": heading,
                                 "text": "\n\n".join(paras)})
            child_index = 0
            for child in sec.findall("sec"):
                child_index += 1
                walk(child, f"{path}.{child_index}" if path else str(child_index))

        index = 1
        base = 2 if loose else 1
        for sec in body.findall("sec"):
            path = str(base + index - 1)
            walk(sec, path)
            index += 1

    references: list[dict[str, str]] = []
    ref_list = article.find("back/ref-list")
    if ref_list is not None:
        for ref in ref_list.findall("ref"):
            label = _text(ref.find("label"))
            citation = ref.find("mixed-citation")
            if citation is None:
                citation = ref.find("element-citation")
            text = _text(citation) if citation is not None else _text(ref)
            doi_ref = ""
            if citation is not None:
                for pub in citation.findall("pub-id"):
                    if pub.attrib.get("pub-id-type") == "doi" and pub.text:
                        doi_ref = pub.text.strip().lower()
            if text or doi_ref:
                references.append({"label": label, "text": text, "doi": doi_ref})

    license_text = ""
    license_type = ""
    permissions = meta.find("permissions")
    if permissions is not None:
        lic = permissions.find("license")
        if lic is not None:
            license_type = lic.attrib.get("license-type", "")
            license_text = _text(lic)
            if not license_type:
                for child in lic.iter():
                    content_type = child.attrib.get("content-type", "")
                    if content_type:
                        license_type = content_type
                        break
        if not license_text:
            license_text = _text(permissions.find("copyright-statement"))
        if license_type:
            aliases = {
                "ccbylicense": "cc-by",
                "ccbysalicense": "cc-by-sa",
                "ccbynclicense": "cc-by-nc",
                "ccbyncndlicense": "cc-by-nc-nd",
            }
            license_type = aliases.get(license_type.strip().lower(), license_type)
        elif license_text:
            import re as _re
            match = _re.search(r"creativecommons\.org/licenses/([a-z0-9-]+)", license_text)
            if match:
                license_type = "cc-" + match.group(1).lower()

    return {
        "title": title,
        "doi": doi,
        "abstract": "\n\n".join(abstract_parts),
        "sections": [s for s in sections if s["text"].strip()],
        "references": references,
        "license": license_type or license_text[:160],
        "license_type": license_type,
    }


def outline(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"path": s["path"], "heading": s["heading"], "chars": len(s["text"])}
            for s in sections]


def select_sections(sections: list[dict[str, Any]], selector: str | None) -> list[dict[str, Any]]:
    if not selector:
        return sections
    needle = selector.strip().casefold()
    if not needle:
        return sections
    matched = [s for s in sections if str(s["path"]).casefold() == needle
               or str(s["path"]).casefold().startswith(needle + ".")]
    if matched:
        return matched
    by_heading = [s for s in sections if needle in str(s["heading"]).casefold()]
    if by_heading:
        return by_heading
    available = "; ".join(f"{s['path']} {s['heading']}" for s in sections) or "(none)"
    raise validation(f"Section not found: {selector}", param="section",
                     hint=f"Available sections: {available}. Use `paper fulltext <id> --outline`.")


def truncate_sections(sections: list[dict[str, Any]], max_chars: int | None) -> tuple[list[dict], bool]:
    if not max_chars or max_chars <= 0:
        return sections, False
    used = 0
    out = []
    for section in sections:
        text = section["text"]
        remaining = max_chars - used
        if remaining <= 0:
            break
        if len(text) <= remaining:
            out.append(section)
            used += len(text)
        else:
            clipped, _ = truncate(text, remaining)
            out.append({**section, "text": clipped})
            used = max_chars
            return out, True
    return out, len(out) < len(sections)


def pdf_to_sections(path: str) -> list[dict[str, Any]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise config_error(
            "PDF text extraction needs the optional pypdf dependency",
            hint="Install with `pip install 'lifescience-academic-cli[pdf]'`, or use `paper pdf` to download and read it yourself.",
        ) from exc
    reader = PdfReader(path)
    sections = []
    for index, page in enumerate(reader.pages, 1):
        text = clean_text(page.extract_text() or "")
        if text:
            sections.append({"path": str(index), "heading": f"Page {index}", "text": text})
    return sections
