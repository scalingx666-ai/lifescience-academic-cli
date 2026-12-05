"""Text normalization, title matching, and HTML→sections extraction."""

from __future__ import annotations

import html
import re
import unicodedata
from difflib import SequenceMatcher
from html.parser import HTMLParser

_WS = re.compile(r"\s+")
_TAGS = re.compile(r"<[^>]+>")
_NON_WORD = re.compile(r"[^\w\s]+", re.UNICODE)
_SECTION_NO = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+")


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    text = html.unescape(str(value))
    text = _TAGS.sub(" ", text)
    text = text.replace("\u00a0", " ")
    return _WS.sub(" ", text).strip()


def clean_lines(value: str | None) -> str:
    if not value:
        return ""
    text = html.unescape(str(value)).replace("\r\n", "\n").replace("\r", "\n")
    lines = [_WS.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def truncate(text: str, limit: int | None) -> tuple[str, bool]:
    if not limit or limit <= 0 or len(text) <= limit:
        return text, False
    return text[: max(0, limit - 1)].rstrip() + "…", True


def normalize_title(value: str | None) -> str:
    text = clean_text(value).casefold()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _NON_WORD.sub(" ", text)
    return _WS.sub(" ", text).strip()


def title_tokens(value: str | None) -> set[str]:
    return {t for t in normalize_title(value).split() if len(t) > 1}


def title_similarity(a: str | None, b: str | None) -> float:
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return 0.0
    jaccard = len(ta & tb) / len(ta | tb)
    ratio = SequenceMatcher(None, normalize_title(a), normalize_title(b)).ratio()
    return max(jaccard, ratio)


def normalize_journal(value: str | None) -> str:
    text = clean_text(value).casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    text = _WS.sub(" ", text).strip()
    for prefix in ("the ",):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


def surname(value: str | None) -> str:
    text = clean_text(value)
    if not text:
        return ""
    if "," in text:
        return text.split(",", 1)[0].strip().casefold()
    parts = text.split()
    return (parts[-1] if parts else "").casefold()


def expand_pages(value: str | None) -> str:
    """'436-44' -> '436-444' (PubMed often abbreviates the end page)."""
    text = clean_text(value)
    match = re.match(r"^([A-Za-z]?)(\d+)\s*[-–]\s*(\d+)$", text)
    if not match:
        return text
    prefix, start, end = match.groups()
    if len(end) < len(start):
        end = start[: len(start) - len(end)] + end
    return f"{prefix}{start}-{end}".replace("-", "–")


def slugify(value: str, limit: int = 80) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s.-]", "", text, flags=re.UNICODE)
    text = re.sub(r"[\s_]+", "-", text).strip("-.")
    return (text[:limit].rstrip("-.") or "paper")


def reconstruct_abstract(inverted: dict | None) -> str:
    """OpenAlex stores abstracts as {token: [positions]}."""
    if not isinstance(inverted, dict) or not inverted:
        return ""
    pairs: list[tuple[int, str]] = []
    for token, positions in inverted.items():
        if isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int):
                    pairs.append((pos, str(token)))
    pairs.sort()
    return " ".join(token for _, token in pairs)


class _TextExtractor(HTMLParser):
    """Extract readable blocks from an HTML article, preserving headings."""

    BLOCK = {"p", "div", "section", "li", "figcaption", "td", "th"}
    SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript"}
    HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._buf: list[str] = []
        self._skip = 0
        self._heading_level = 0
        self._in_article = 0
        self._article_seen = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self.SKIP:
            self._skip += 1
        if tag in ("article", "main"):
            self._in_article += 1
            self._article_seen = True
        if tag in self.HEADINGS:
            self._flush()
            self._heading_level = int(tag[1])
        elif tag in self.BLOCK:
            self._flush()
        elif tag == "br":
            self._buf.append("\n")
        elif tag == "math":
            self._buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in self.HEADINGS:
            self._flush(heading=self._heading_level)
            self._heading_level = 0
        elif tag in self.BLOCK:
            self._flush()
        if tag in ("article", "main") and self._in_article:
            self._in_article -= 1

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._article_seen and not self._in_article:
            return
        if data.strip():
            self._buf.append(data)

    def _flush(self, heading: int = 0) -> None:
        text = _WS.sub(" ", "".join(self._buf)).strip()
        self._buf = []
        if text:
            self.blocks.append((f"h{heading}" if heading else "p", text))

    def close(self) -> None:
        self._flush()
        super().close()


def html_to_sections(document: str, *, title: str = "") -> list[dict]:
    """Convert an HTML article into numbered sections.

    Returns [{"path": "1.2", "heading": "...", "text": "..."}]. Text before the
    first heading becomes "Abstract" when it looks like an abstract, otherwise
    "Body".
    """
    parser = _TextExtractor()
    try:
        parser.feed(document)
        parser.close()
    except Exception:
        pass

    blocks = list(parser.blocks)
    level_shift = 0
    if title and blocks:
        first_kind, first_text = blocks[0]
        if first_kind.startswith("h") and normalize_title(first_text) == normalize_title(title):
            level_shift = int(first_kind[1] or 1)
            idx = 1
            while idx < len(blocks) and not blocks[idx][0].startswith("h"):
                idx += 1
            blocks = blocks[idx:]

    sections: list[dict] = []
    counters = [0, 0, 0]
    current = {"path": "0", "heading": "", "paras": [], "explicit": False}

    def flush() -> None:
        if not current["paras"]:
            return
        heading = current["heading"]
        path = current["path"]
        text = "\n\n".join(current["paras"])
        if not heading:
            first = text[:400].casefold()
            heading = "Abstract" if ("abstract" in first or len(text) < 1200) else "Body"
            path = "0"
        sections.append({"path": path, "heading": heading, "text": text,
                         "explicit": bool(current.get("explicit"))})
        current["paras"] = []
        current["explicit"] = False

    for kind, text in blocks:
        if kind.startswith("h"):
            level = int(kind[1] or 2) - level_shift
            level = min(max(level, 1), 3)
            flush()
            numbered = _SECTION_NO.match(text)
            if numbered:
                path = numbered.group(0).strip().rstrip(".)")
                parts = [int(x) for x in path.split(".")][:3]
                counters[:] = [0, 0, 0]
                for i, value in enumerate(parts):
                    counters[i] = value
                current["explicit"] = True
            else:
                counters[level - 1] += 1
                for idx in range(level, 3):
                    counters[idx] = 0
                path = ".".join(str(counters[i]) for i in range(level) if counters[i] > 0)
                current["explicit"] = False
            current["heading"] = text
            current["path"] = path or "1"
        else:
            current["paras"].append(text)
    flush()

    if not sections and title:
        return []

    if title:
        sections = [s for s in sections if normalize_title(s["heading"]) != normalize_title(title)]

    cleaned: list[dict] = []
    seen: set[tuple[str, str]] = set()
    seen_abstract = False
    for section in sections:
        heading_key = normalize_title(section["heading"])
        text_key = section["text"][:160]
        if heading_key == "abstract":
            if seen_abstract:
                continue
            seen_abstract = True
            section["path"] = "0"
        key = (heading_key, text_key)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(section)

    counters = [0, 0, 0]
    for section in cleaned:
        explicit = bool(section.pop("explicit", False))
        if section["path"] == "0":
            continue
        original_path = section["path"]
        section["heading"] = _SECTION_NO.sub("", section["heading"]).strip() or section["heading"]
        if explicit:
            parts = [int(x) for x in original_path.split(".")][:3]
            counters[:] = [0, 0, 0]
            for i, value in enumerate(parts):
                counters[i] = value
            continue
        level = min(3, max(1, original_path.count(".") + 1))
        while level > 1 and counters[level - 2] == 0:
            level -= 1
        counters[level - 1] += 1
        for idx in range(level, 3):
            counters[idx] = 0
        section["path"] = ".".join(str(counters[i]) for i in range(level))
    return cleaned


def html_to_text(document: str) -> str:
    sections = html_to_sections(document)
    if sections:
        return "\n\n".join(
            (f"# {s['heading']}\n\n{s['text']}" if s["heading"] else s["text"])
            for s in sections
        )
    parser = _TextExtractor()
    try:
        parser.feed(document)
        parser.close()
    except Exception:
        pass
    return "\n\n".join(text for _, text in parser.blocks)
