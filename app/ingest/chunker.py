"""Split page text into chunks, keeping page numbers and section titles.

Beginner note: an LLM cannot read a 500-page PDF at once, so we cut it into
small "chunks" (~300 tokens) and later fetch only the relevant ones. Chunks
never cross a page boundary, so every chunk has an exact page number.
"""

import re
from dataclasses import dataclass

# "SECTION IV: OBJECTS OF THE ISSUE", "RISK FACTORS", "1.2 Business Overview"
_HEADING = re.compile(
    r"^(SECTION\s+[IVXLC0-9]+\b.*|[A-Z][A-Z0-9 ,&'()/\-:]{5,90}|\d+(\.\d+)*\s+[A-Z][A-Za-z ,&'()/\-]{3,80})$"
)


@dataclass
class Chunk:
    page: int
    section: str
    text: str


def find_heading(line: str) -> str | None:
    line = line.strip()
    if 5 < len(line) <= 100 and _HEADING.match(line) and not re.fullmatch(r"[\d,.\s%()-]+", line):
        return line
    return None


def strip_running_lines(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Remove running headers/footers (e.g. 'Company | DRHP' or 'Page 12') before chunking.
    A line counts as running if, ignoring digits, it appears on 40%+ of pages (docs of 3+ pages).
    Page.text in the database stays untouched, so the source drawer still shows the real page."""
    if len(pages) < 3:
        return pages
    norm = lambda ln: re.sub(r"\d+", "#", ln.strip())  # noqa: E731
    counts: dict[str, int] = {}
    for _, text in pages:
        for ln in {norm(x) for x in text.splitlines() if len(x.strip()) >= 6}:
            counts[ln] = counts.get(ln, 0) + 1
    running = {ln for ln, c in counts.items() if c >= 2 and c >= 0.4 * len(pages)}
    return [(n, "\n".join(x for x in t.splitlines() if norm(x) not in running)) for n, t in pages]


def chunk_pages(
    pages: list[tuple[int, str]], chunk_tokens: int = 300, overlap_tokens: int = 40
) -> list[Chunk]:
    """pages: [(page_number, text)]. About 0.75 words per token is a good rule of thumb."""
    size = max(40, int(chunk_tokens * 0.75))
    overlap = min(int(overlap_tokens * 0.75), size // 2)
    section = ""
    chunks: list[Chunk] = []
    for page_no, text in pages:
        words: list[str] = []
        page_section = section
        for line in text.splitlines():
            h = find_heading(line)
            if h:
                section = h
                if not words:
                    page_section = h
            words.extend(line.split())
        if not words:
            continue
        step = max(1, size - overlap)
        for start in range(0, len(words), step):
            piece = words[start : start + size]
            if len(piece) < 8 and start > 0:  # tiny tail already covered by overlap
                break
            chunks.append(Chunk(page_no, page_section or section, " ".join(piece)))
            if start + size >= len(words):
                break
    return chunks
