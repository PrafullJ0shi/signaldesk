"""Text helpers: tokenisation, sentence splitting, similarity. Standard library only."""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?%?")
_SENT_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])|\n+")

STOPWORDS = frozenset(
    """a an the and or but if of to in on for with at by from as is are was were be been being it its
    this that these those has have had do does did will would can could may might shall should not no
    than then so such into over under about after before during per we our us you your they their he she
    his her i me my""".split()
)

# Zero-width and bidi control characters sometimes used to hide instructions.
INVISIBLE = "".join(
    chr(c)
    for c in [0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069]
)
_INVISIBLE_RE = re.compile("[" + INVISIBLE + "]")
_HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.S)


def strip_invisible(text: str) -> str:
    return _INVISIBLE_RE.sub("", text)


def has_invisible(text: str) -> bool:
    return bool(_INVISIBLE_RE.search(text))


def html_comments(text: str) -> list[str]:
    return [m.group(1) for m in _HTML_COMMENT.finditer(text)]


def normalise(text: str) -> str:
    """Whitespace-collapsed, NFKC-normalised text used for quote matching."""
    text = strip_invisible(unicodedata.normalize("NFKC", text))
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str, keep_stop: bool = False) -> list[str]:
    toks = _WORD.findall(strip_invisible(text).lower())
    if keep_stop:
        return toks
    return [t for t in toks if t not in STOPWORDS]


def sentences(text: str) -> list[tuple[int, int, str]]:
    """Split into sentences, returning (start, end, sentence) with offsets into the original text."""
    out: list[tuple[int, int, str]] = []
    pos = 0
    for part in _SENT_END.split(text):
        if part is None:
            continue
        idx = text.find(part, pos)
        if idx < 0:
            idx = pos
        start, end = idx, idx + len(part)
        stripped = part.strip()
        if stripped:
            s2 = start + (len(part) - len(part.lstrip()))
            out.append((s2, s2 + len(stripped), stripped))
        pos = end
    return out


def shingles(text: str, k: int = 3) -> set[tuple[str, ...]]:
    toks = tokens(text, keep_stop=True)
    if len(toks) < k:
        return {tuple(toks)} if toks else set()
    return {tuple(toks[i : i + k]) for i in range(len(toks) - k + 1)}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def cosine_counts(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0
