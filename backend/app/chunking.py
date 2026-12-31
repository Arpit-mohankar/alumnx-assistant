"""Split the Knowledge Base .docx into chunks for retrieval.

The document already has clear headings, so each chunk is one headed section:
- short neighbouring sections are merged, but never across different subsections
- long tables are split between rows, with the header row repeated
- other long sections are split between paragraphs
- every chunk starts with its heading path, so it makes sense on its own
There is no overlap because a chunk never ends in the middle of a thought.
"""
import re
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MIN_TOKENS = 120
MAX_TOKENS = 350


def estimate_tokens(text: str) -> int:
    """Gemini averages about 4 characters per token."""
    return len(text) // 4


@dataclass
class Chunk:
    id: str
    title: str
    text: str

    @property
    def content(self) -> str:
        return f"{self.title}\n{self.text}"


@dataclass
class _Section:
    path: tuple[str, ...]  # heading 1, 2 and 3 above this text
    text: str

    @property
    def parent(self) -> tuple[str, ...]:
        return self.path[: max(1, len(self.path) - 1)]


def _text(el) -> str:
    text = " ".join("".join(t.text or "" for t in p.iter(W + "t")).strip() for p in el.iter(W + "p")).strip()
    # The curriculum table puts the weekly project and the Saturday project in one cell. Keep them apart.
    return text.replace(" Sat: ", "; Saturday session: ")


def _split_table(rows: list[str], limit: int) -> list[str]:
    if estimate_tokens("\n".join(rows)) <= limit or len(rows) < 3:
        return ["\n".join(rows)]
    header, body = rows[0], rows[1:]
    parts = -(-estimate_tokens("\n".join(body)) // (limit - estimate_tokens(header)))
    size = -(-len(body) // parts)
    return ["\n".join([header, *body[i : i + size]]) for i in range(0, len(body), size)]


def _split_paragraphs(parts: list[str]) -> list[str]:
    total = estimate_tokens("\n".join(parts))
    if total <= MAX_TOKENS:
        return ["\n".join(parts)]
    target = total / -(-total // MAX_TOKENS)
    pieces, current = [], []
    for part in parts:
        is_quote = part.startswith("“")  # keep a quote with the name above it
        if current and not is_quote and estimate_tokens("\n".join([*current, part])) > target * 1.1:
            pieces.append("\n".join(current))
            current = []
        current.append(part)
    return [*pieces, "\n".join(current)]


def _read_sections(path: str) -> list[_Section]:
    with zipfile.ZipFile(path) as z:
        body = ET.fromstring(z.read("word/document.xml")).find(W + "body")
    sections, headings, parts = [], ["Overview"], []

    def flush():
        if parts:
            sections.extend(_Section(tuple(headings), t) for t in _split_paragraphs(parts))
            parts.clear()

    for el in body:
        if el.tag == W + "tbl":
            rows = [" | ".join(_text(c) for c in r.findall(W + "tc")) for r in el.findall(W + "tr")]
            parts.extend(_split_table([r for r in rows if r.strip(" |")], MAX_TOKENS))
            continue
        text = _text(el)
        if not text:
            continue
        style = el.find(f"{W}pPr/{W}pStyle")
        level = re.fullmatch(r"[Hh]eading(\d)", style.get(W + "val")) if style is not None else None
        if level:
            flush()
            headings[int(level[1]) - 1 :] = [re.sub(r"\s+", " ", text)]
        else:
            parts.append(text)
    flush()
    return sections


def _can_merge(group: list[_Section], new: _Section) -> bool:
    first = group[0]
    related = new.parent == first.parent or new.parent == first.path
    size, extra = sum(estimate_tokens(s.text) for s in group), estimate_tokens(new.text)
    return related and min(size, extra) < MIN_TOKENS and size + extra <= MAX_TOKENS


def build_chunks(path: str) -> list[Chunk]:
    groups: list[list[_Section]] = []
    for section in _read_sections(path):
        if groups and _can_merge(groups[-1], section):
            groups[-1].append(section)
        else:
            groups.append([section])

    chunks = []
    for n, group in enumerate(groups, 1):
        if len(group) == 1:
            title, text = " > ".join(group[0].path), group[0].text
        else:
            shared = group[0].parent
            title = " > ".join(shared)
            text = "\n\n".join(" > ".join(s.path[len(shared) :] or s.path[-1:]) + "\n" + s.text for s in group)
        chunks.append(Chunk(f"kb-{n:02d}", title, text))
    return chunks
