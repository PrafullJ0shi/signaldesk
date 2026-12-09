"""Data model shared by every stage of the desk."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Company:
    company_id: str
    name: str
    sector: str


@dataclass
class Document:
    """One piece of text the desk may read: filing, transcript, macro event, news or social post."""

    doc_id: str
    kind: str  # filing | transcript | results | macro | news | social
    date: str  # ISO date (shifted by the organisers in the real dataset)
    text: str
    company_id: str = ""  # "" or "MARKET" for market-wide items
    source: str = ""
    source_type: str = ""  # exchange | company | regulator | news | social | blog
    author_id: str = ""
    author_age_days: int | None = None
    title: str = ""
    origin: str = "dataset"  # dataset | derived | judge_added

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Passage:
    """A sentence-level span of a document, addressed by character offsets."""

    passage_id: str
    doc_id: str
    start: int
    end: int
    text: str


@dataclass
class Citation:
    doc_id: str
    quote: str
    passage_id: str = ""
    start: int = -1
    end: int = -1
    verified: bool | None = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Claim:
    claim_id: str
    text: str
    agent: str
    company_id: str
    polarity: float  # -1 bearish .. +1 bullish, 0 descriptive
    citations: list[Citation] = field(default_factory=list)
    status: str = "unverified"  # verified | rejected
    reject_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class AgentView:
    agent: str
    role: str
    company_id: str
    stance: float  # -1 .. +1
    confidence: float  # 0 .. 1
    summary: str
    claim_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
