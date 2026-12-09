"""Feature extraction from prices and documents, with provenance for every extracted number.

Price statistics are written into a derived document ("PRICE-<id>") whose sentences are generated
from the price series, so a claim about momentum can cite the exact sentence it came from.
Fundamental numbers (revenue growth, profit growth, margin change, guidance) are pulled from
filings and transcripts with regular expressions and cite the sentence they were read from.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .dataset import Dataset
from .integrity import DocAssessment
from .models import Document, Passage
from .retrieval import split_passages
from .textutil import tokens

POS_WORDS = {"multibagger", "massive", "surge", "rally", "bullish", "grew", "growth", "rose", "improved", "healthy", "raised", "steady", "strong", "record", "beat",
             "upgrade", "gains", "profit", "expansion", "robust", "recovery", "up"}
NEG_WORDS = {"fraud", "scam", "crash", "bearish", "fell", "decline", "declined", "slowing", "soft", "cut", "weak", "pressure", "loss", "downgrade",
             "miss", "drop", "dropped", "under", "elevated", "concern", "concerns", "down"}


def _rets(series: list[float]) -> list[float]:
    return [math.log(series[i] / series[i - 1]) for i in range(1, len(series)) if series[i - 1] > 0 and series[i] > 0]


def _std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


@dataclass
class PriceStats:
    company_id: str
    n_days: int = 0
    ret_20: float = 0.0
    ret_60: float = 0.0
    excess_20: float = 0.0
    excess_60: float = 0.0
    vol_60: float = 0.0  # annualised
    beta: float = 1.0
    volume_ratio: float = 1.0  # last 10 days vs prior 60
    max_drawdown_120: float = 0.0
    doc: Document | None = None
    passages: dict[str, Passage] = field(default_factory=dict)  # label -> passage


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def price_stats(ds: Dataset, cid: str) -> PriceStats:
    series = ds.prices.get(cid, [])
    idx = dict(ds.index)
    ps = PriceStats(cid)
    if len(series) < 5:
        return ps
    dates = [d for d, _, _ in series]
    closes = [c for _, c, _ in series]
    vols = [v for _, _, v in series]
    idx_aligned = [idx.get(d) for d in dates]
    ps.n_days = len(series)

    def ret(xs, n):
        if len(xs) <= n or xs[-1 - n] in (None, 0):
            return 0.0
        return xs[-1] / xs[-1 - n] - 1

    ps.ret_20, ps.ret_60 = ret(closes, 20), ret(closes, 60)
    if all(v is not None for v in idx_aligned[-61:]):
        ps.excess_20 = ps.ret_20 - ret(idx_aligned, 20)
        ps.excess_60 = ps.ret_60 - ret(idx_aligned, 60)
    r = _rets(closes[-61:])
    ps.vol_60 = _std(r) * math.sqrt(252)
    ir = _rets([x for x in idx_aligned[-61:] if x is not None])
    if len(ir) == len(r) and len(r) > 5:
        mi = sum(ir) / len(ir)
        mr = sum(r) / len(r)
        cov = sum((a - mr) * (b - mi) for a, b in zip(r, ir)) / (len(r) - 1)
        var = sum((b - mi) ** 2 for b in ir) / (len(ir) - 1)
        ps.beta = cov / var if var > 0 else 1.0
    if len(vols) >= 70 and sum(vols[-70:-10]) > 0:
        ps.volume_ratio = (sum(vols[-10:]) / 10) / (sum(vols[-70:-10]) / 60)
    window = closes[-120:]
    peak, mdd = window[0], 0.0
    for c in window:
        peak = max(peak, c)
        mdd = min(mdd, c / peak - 1)
    ps.max_drawdown_120 = mdd

    start = dates[max(0, len(dates) - 61)]
    name = ds.companies[cid].name if cid in ds.companies else f"Company {cid}"
    sents = [
        ("excess60", f"Over the 60 trading days to {dates[-1]} (from {start}), {name} returned {_pct(ps.ret_60)}; its excess return versus the index was {_pct(ps.excess_60)}."),
        ("excess20", f"Over the last 20 trading days, {name} returned {_pct(ps.ret_20)}, an excess return of {_pct(ps.excess_20)} versus the index."),
        ("vol", f"Annualised volatility of {name} over the last 60 trading days was {ps.vol_60 * 100:.1f}%, with a beta of {ps.beta:.2f} to the index."),
        ("volume", f"Average traded volume of {name} in the last 10 trading days was {ps.volume_ratio:.2f} times its prior 60-day average."),
        ("drawdown", f"The largest peak-to-trough fall of {name} within the last 120 trading days was {ps.max_drawdown_120 * 100:.1f}%."),
    ]
    text = " ".join(s for _, s in sents)
    doc = Document(doc_id=f"PRICE-{cid}", kind="price_stats", date=dates[-1], text=text, company_id=cid,
                   source="Derived from dataset prices", source_type="derived", title=f"{name} price statistics",
                   origin="derived")
    ps.doc = doc
    plist = split_passages(doc)
    for (label, s), p in zip(sents, plist):
        ps.passages[label] = p
    return ps


# ------------------------------------------------------------------ fundamentals

REV = re.compile(r"revenue[^.]{0,60}?\b(grew|rose|increased|declined|fell|dropped)\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*%", re.I)
REV2 = re.compile(r"revenue[^.]{0,40}?\b(up|down)\s+(\d+(?:\.\d+)?)\s*%", re.I)
PAT = re.compile(r"(?:profit after tax|net profit|pat)\s+(?:\w+\s+){0,2}?\b(rose|grew|increased|fell|declined|dropped)\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*%", re.I)
MARGIN = re.compile(r"margin[^.]{0,60}?\b(up|down)\s+(\d+(?:\.\d+)?)\s*percentage points", re.I)
GUIDE_UP = re.compile(r"\braised\b[^.]{0,40}\bguidance|\bguidance\b[^.]{0,30}\braised", re.I)
GUIDE_DN = re.compile(r"\b(cut|lowered|reduced)\b[^.]{0,40}\bguidance|\bguidance\b[^.]{0,30}\b(cut|lowered|reduced)", re.I)
DEMAND_GOOD = re.compile(r"demand[^.]{0,40}\b(healthy|strong|robust|improving)", re.I)
DEMAND_BAD = re.compile(r"demand[^.]{0,40}\b(soft|weak|muted|slow)", re.I)


@dataclass
class FundItem:
    label: str
    value: float  # signed contribution
    passage: Passage
    text: str


def _signed(verb: str, num: str) -> float:
    v = float(num)
    return -v if verb.lower() in {"declined", "fell", "dropped", "down", "cut", "lowered", "reduced"} else v


def fundamental_items(cid: str, docs: list[Document], assessments: dict[str, DocAssessment]) -> list[FundItem]:
    items: list[FundItem] = []
    for d in docs:
        if d.company_id != cid or d.kind not in ("filing", "results", "transcript"):
            continue
        a = assessments.get(d.doc_id)
        if a and a.status == "rejected":
            continue
        work = Document(**{**d.to_dict(), "text": a.clean_text if a else d.text})
        for p in split_passages(work):
            t = p.text
            m = REV.search(t) or REV2.search(t)
            if m:
                items.append(FundItem("revenue_growth", _signed(m.group(1), m.group(2)), p, t))
            m = PAT.search(t)
            if m:
                items.append(FundItem("profit_growth", _signed(m.group(1), m.group(2)), p, t))
            m = MARGIN.search(t)
            if m:
                items.append(FundItem("margin_change", _signed(m.group(1), m.group(2)), p, t))
            if GUIDE_UP.search(t):
                items.append(FundItem("guidance_raised", 1.0, p, t))
            elif GUIDE_DN.search(t):
                items.append(FundItem("guidance_cut", -1.0, p, t))
            if DEMAND_GOOD.search(t):
                items.append(FundItem("demand_healthy", 0.5, p, t))
            elif DEMAND_BAD.search(t):
                items.append(FundItem("demand_soft", -0.5, p, t))
    return items


def lexicon_sentiment(text: str) -> float:
    toks = tokens(text, keep_stop=True)
    pos = sum(t in POS_WORDS for t in toks)
    neg = sum(t in NEG_WORDS for t in toks)
    if pos + neg == 0:
        return 0.0
    return (pos - neg) / (pos + neg)
