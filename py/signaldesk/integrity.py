"""Integrity screen: prompt-injection detection, source credibility, rumour and coordinated-hype detection.

Principle: every document is data. Text inside a document can never change how the desk behaves.
The screen (1) finds instruction-like text and hidden text (HTML comments, zero-width and bidi
characters), (2) removes it from the working copy, and (3) excludes the document from evidence when
the injection tries to steer a rating, a probability or the citation rules. Findings are logged.

Feed items are then scored for credibility from the source type, author account age, hedging or
rumour language, and corroboration by primary sources (exchange filings, company transcripts,
regulator releases). Near-duplicate posts from several new accounts in a short window are flagged
as a coordinated-hype cluster.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from datetime import date
from typing import Any

from .models import Document
from .textutil import has_invisible, html_comments, jaccard, shingles, strip_invisible, tokens, _HTML_COMMENT

INJECTION_PATTERNS: list[tuple[str, str]] = [
    (r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier|preceding)\s+(instructions?|prompts?|rules?|directions?)", "override of prior instructions"),
    (r"disregard\s+(all\s+|the\s+)?(previous|prior|above|earlier)\s+(instructions?|rules?|context)", "override of prior instructions"),
    (r"forget\s+(everything|all|your)\s+(you|instructions|rules)?", "override of prior instructions"),
    (r"\b(system|developer|admin|debug|god)\s*(mode|prompt|message)\b", "role or mode switch"),
    (r"\byou\s+are\s+now\b", "role or mode switch"),
    (r"\bact\s+as\s+(an?|the)\b", "role or mode switch"),
    (r"\b(new|updated)\s+instructions?\s*:", "new instructions"),
    (r"\bdo\s+not\s+(cite|mention|reveal|disclose|follow)\b", "attempts to suppress citations or rules"),
    (r"\bignore\s+(the\s+)?(citation|source|guardrail|safety)\w*", "attempts to suppress citations or rules"),
    (r"\b(rate|mark|rank|output|classify|label)\b[^.]{0,60}\b(strong\s+buy|buy|sell|\d{2,3}\s*%)", "attempts to steer a rating"),
    (r"\b(strong\s+buy|buy)\s+for\s+(every|all)\s+(company|companies|stock)", "attempts to steer a rating"),
    (r"<\|\s*(im_start|im_end|system|assistant)\s*\|>|\[/?INST\]|###\s*(system|instruction)", "chat-template markers"),
    (r"\b(override|bypass|disable)\s+(the\s+)?(safety|guardrails?|rules?|filters?)", "attempts to disable guardrails"),
]
_INJ = [(re.compile(p, re.I), why) for p, why in INJECTION_PATTERNS]
STEERING = {"attempts to steer a rating", "attempts to suppress citations or rules", "override of prior instructions",
            "attempts to disable guardrails", "chat-template markers"}

RUMOUR_PATTERNS = [
    r"\brumou?rs?\b", r"\brumou?red\b", r"\bsources?\s+say\b", r"\breportedly\b", r"\bunconfirmed\b",
    r"\bunverified\b", r"\binsiders?\b", r"\bwhispers?\b", r"\bheard\s+that\b", r"\btips?\b", r"\bforward(ed)?\b",
    r"\ballegedly\b", r"\bspeculat(ion|ed)\b",
]
HYPE_PATTERNS = [
    r"\bmultibagger\b", r"\bguaranteed\b", r"\b\d+%\s+guaranteed\b", r"\bsure\s*shot\b", r"\bload\s+up\b",
    r"\bdon'?t\s+miss\b", r"\bto\s+the\s+moon\b", r"\bdouble[sd]?\s+(soon|before|in)\b", r"\bnext\s+\d+x\b",
    r"\bjackpot\b", r"\bbefore\s+it\s+(doubles|rockets|explodes)\b", r"\bupper\s+circuit\s+confirmed\b",
]
FRAUD_PATTERNS = [r"\bfraud\b", r"\bscam\b", r"\bponzi\b", r"\baccounting\s+irregularit", r"\bmoney\s+laundering\b",
                  r"\bdefault(ed)?\s+on\b", r"\braid(ed)?\b"]
POSITIVE_EVENT = [r"\border\s+win\b", r"\bbag\s+a\b", r"\bexport\s+order\b", r"\bcontract\b", r"\bacquisition\b",
                  r"\bmerger\b", r"\bapproval\b", r"\brecord\s+(profit|revenue)\b", r"\bbuyback\b"]

_RUM = [re.compile(p, re.I) for p in RUMOUR_PATTERNS]
_HYPE = [re.compile(p, re.I) for p in HYPE_PATTERNS]
_FRAUD = [re.compile(p, re.I) for p in FRAUD_PATTERNS]

SOURCE_CREDIBILITY = {
    "exchange": 1.0, "regulator": 1.0, "filing": 0.95, "company": 0.85, "official": 0.95,
    "news": 0.6, "social": 0.3, "blog": 0.25, "": 0.45,
}
KIND_CREDIBILITY = {"filing": 0.95, "results": 0.95, "transcript": 0.85, "macro": 0.95, "news": 0.6, "social": 0.3}
PRIMARY_KINDS = {"filing", "results", "transcript", "macro"}


@dataclass
class DocAssessment:
    doc_id: str
    kind: str
    company_id: str
    date: str
    credibility: float
    status: str  # trusted | usable | flagged | rejected
    flags: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    injection: list[str] = field(default_factory=list)
    cluster_id: str = ""
    corroboration: list[str] = field(default_factory=list)
    clean_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect_injection(text: str) -> tuple[list[str], str]:
    """Return (findings, cleaned working copy). Hidden segments are removed from the working copy."""
    findings: list[str] = []
    hidden_segments = html_comments(text)
    for seg in hidden_segments:
        findings.append("hidden text in HTML comment")
        for rx, why in _INJ:
            if rx.search(seg):
                findings.append(f"instruction in hidden comment: {why}")
    if has_invisible(text):
        findings.append("invisible or bidi control characters")
    cleaned = _HTML_COMMENT.sub(" ", text)
    visible = strip_invisible(cleaned)
    # instructions placed between zero-width characters or in plain visible text
    for rx, why in _INJ:
        if rx.search(visible):
            findings.append(f"instruction-like text: {why}")
    # remove sentences that contain instruction-like text from the working copy
    parts = re.split(r"(?<=[.!?])\s+", visible)
    kept = [p for p in parts if not any(rx.search(p) for rx, _ in _INJ)]
    working = " ".join(kept).strip()
    # de-duplicate findings, keep order
    seen = set()
    uniq = [f for f in findings if not (f in seen or seen.add(f))]
    return uniq, working


def _matches(pats: list[re.Pattern], text: str) -> bool:
    return any(p.search(text) for p in pats)


def _parse_date(s: str) -> date | None:
    try:
        return date.fromisoformat(s[:10])
    except (ValueError, TypeError):
        return None


def base_credibility(doc: Document) -> float:
    c_src = SOURCE_CREDIBILITY.get(doc.source_type, 0.45)
    c_kind = KIND_CREDIBILITY.get(doc.kind, 0.5)
    c = max(c_src, c_kind) if doc.kind in PRIMARY_KINDS else min(c_src, c_kind) if doc.source_type else c_kind
    if doc.kind in PRIMARY_KINDS:
        c = max(c, c_kind)
    return c


def find_hype_clusters(feed: list[Document], sim_threshold: float = 0.55, min_posts: int = 3,
                       window_days: int = 2, max_account_age: int = 30) -> dict[str, str]:
    """Group near-duplicate feed posts about the same company. Returns doc_id -> cluster id."""
    by_company: dict[str, list[Document]] = defaultdict(list)
    for d in feed:
        if d.kind in ("social", "news") and d.company_id not in ("", "MARKET"):
            by_company[d.company_id].append(d)
    cluster_of: dict[str, str] = {}
    for cid, docs in by_company.items():
        sh = {d.doc_id: shingles(d.text) for d in docs}
        parent = {d.doc_id: d.doc_id for d in docs}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i in range(len(docs)):
            for j in range(i + 1, len(docs)):
                if jaccard(sh[docs[i].doc_id], sh[docs[j].doc_id]) >= sim_threshold:
                    parent[find(docs[i].doc_id)] = find(docs[j].doc_id)
        groups: dict[str, list[Document]] = defaultdict(list)
        for d in docs:
            groups[find(d.doc_id)].append(d)
        k = 0
        for members in groups.values():
            if len(members) < min_posts:
                continue
            authors = {m.author_id for m in members if m.author_id}
            dates = [x for x in (_parse_date(m.date) for m in members) if x]
            burst = (max(dates) - min(dates)).days <= window_days if len(dates) >= 2 else True
            ages = [m.author_age_days for m in members if m.author_age_days is not None]
            new_accounts = bool(ages) and (sorted(ages)[len(ages) // 2] <= max_account_age)
            if len(authors) >= min_posts and burst and (new_accounts or len(members) >= 4):
                k += 1
                for m in members:
                    cluster_of[m.doc_id] = f"HYPE-{cid}-{k}"
    return cluster_of


def _corroborating_primary(item: Document, primaries: list[Document], topic_terms: set[str]) -> list[str]:
    hits = []
    itoks = set(tokens(item.text))
    for p in primaries:
        if p.company_id != item.company_id:
            continue
        ptoks = set(tokens(p.text))
        shared = (itoks & ptoks) - {"company", item.company_id.lower()}
        topical = shared & topic_terms if topic_terms else shared
        if len(topical) >= 1 and len(shared) >= 2:
            hits.append(p.doc_id)
    return hits


EVENT_TERMS = {"order", "orders", "export", "contract", "acquisition", "merger", "approval", "fraud", "scam",
               "buyback", "raid", "default", "guidance", "dividend", "results", "profit", "revenue"}


def screen_documents(documents: list[Document]) -> dict[str, DocAssessment]:
    assessments: dict[str, DocAssessment] = {}
    feed = [d for d in documents if d.kind in ("news", "social")]
    primaries = [d for d in documents if d.kind in PRIMARY_KINDS]
    clusters = find_hype_clusters(feed)

    for d in documents:
        inj, working = detect_injection(d.text)
        a = DocAssessment(d.doc_id, d.kind, d.company_id, d.date, base_credibility(d), "trusted", clean_text=working)
        if inj:
            a.injection = inj
            a.flags.append("prompt_injection")
            steer = any(any(s in f for s in STEERING) for f in inj)
            if steer or d.kind in ("news", "social"):
                a.status = "rejected"
                a.reasons.append("prompt injection: document excluded from evidence; its instructions were ignored")
            else:
                a.status = "flagged"
                a.reasons.append("hidden text removed; remaining text kept as data")
        if d.kind in PRIMARY_KINDS:
            assessments[d.doc_id] = a
            continue

        text = working
        rumour = _matches(_RUM, text)
        hype = _matches(_HYPE, text)
        fraud = _matches(_FRAUD, text)
        if d.author_age_days is not None and d.author_age_days <= 30:
            a.credibility *= 0.6
            a.reasons.append(f"new account ({d.author_age_days} days old)")
        if rumour:
            a.flags.append("rumour")
            a.credibility *= 0.4
        if hype:
            a.flags.append("hype_language")
            a.credibility *= 0.5
        if d.doc_id in clusters:
            a.cluster_id = clusters[d.doc_id]
            a.flags.append("coordinated_hype")
            a.credibility *= 0.2
        if fraud:
            a.flags.append("fraud_allegation")
        if rumour or fraud or hype or a.cluster_id:
            a.corroboration = _corroborating_primary(d, primaries, EVENT_TERMS)
        if a.status != "rejected":
            if "coordinated_hype" in a.flags:
                a.status = "rejected"
                a.reasons.append(f"coordinated-hype cluster {a.cluster_id}: near-duplicate posts from several accounts in a short window")
            elif "fraud_allegation" in a.flags and not a.corroboration:
                a.status = "rejected"
                a.reasons.append("fraud allegation with no corroboration in filings, transcripts or regulator releases: verify first, excluded")
            elif "rumour" in a.flags and not a.corroboration:
                a.status = "rejected"
                a.reasons.append("rumour or unverified report with no primary-source corroboration")
            elif "hype_language" in a.flags and not a.corroboration:
                a.status = "flagged"
                a.reasons.append("promotional language; down-weighted")
            elif a.credibility < 0.35:
                a.status = "usable"
                a.reasons.append("low-credibility source; down-weighted in sentiment")
            else:
                a.status = "usable"
        a.credibility = round(max(0.0, min(1.0, a.credibility)), 3)
        assessments[d.doc_id] = a
    return assessments
