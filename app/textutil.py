"""Small text helpers shared by several modules."""

import re

# Split after . ! ? only when the next sentence starts with a capital letter.
# This keeps "Rs. 195 to Rs. 205" and "p. 12" together.
_SENT_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[(])")


def split_sentences(text: str) -> list[str]:
    flat = re.sub(r"\s*\n\s*", " ", text.strip())  # PDF line wraps are not sentence ends
    return [s.strip() for s in _SENT_END.split(flat) if s.strip()]
