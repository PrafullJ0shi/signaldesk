"""Analyst agents and the judge.

Four analysts look at each company from different angles and argue with cited claims:

* Fundamentals analyst  - filings, results and earnings-call transcripts
* Price-action analyst  - momentum, volatility and volume from the price series
* News & sentiment analyst - news and social posts that passed the integrity screen
* Macro & risk analyst  - macro events and company-specific risk (volatility, drawdown)
* Skeptic reviewer      - challenges the others: manipulation attempts, thin evidence, contradictions

The judge weighs the analysts' stances by confidence, records where they disagree and hands a
combined evidence score to the forecaster. Every claim carries a citation (document id and quoted
passage); the citation verifier removes claims it cannot confirm.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .features import FundItem, PriceStats, lexicon_sentiment
from .integrity import DocAssessment
from .models import AgentView, Citation, Claim, Document, Passage
from .retrieval import split_passages
from .textutil import tokens


@dataclass
class Context:
    company_id: str
    name: str
    sector: str
    docs: list[Document]
    assessments: dict[str, DocAssessment]
    prices: PriceStats
    fundamentals: list[FundItem]
    macro_docs: list[Document]


@dataclass
class Debate:
    company_id: str
    views: list[AgentView] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    judge_notes: list[str] = field(default_factory=list)
    evidence_score: float = 0.0
    disagreement: float = 0.0

    def to_dict(self) -> dict:
        return {
            "company_id": self.company_id,
            "views": [v.to_dict() for v in self.views],
            "claims": [c.to_dict() for c in self.claims],
            "judge_notes": self.judge_notes,
            "evidence_score": round(self.evidence_score, 4),
            "disagreement": round(self.disagreement, 4),
        }


def _clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class _ClaimBook:
    def __init__(self, cid: str):
        self.cid = cid
        self.claims: list[Claim] = []

    def add(self, agent: str, text: str, polarity: float, passages: list[Passage]) -> str:
        cid = f"{self.cid}-{agent[:4].upper()}-{len(self.claims) + 1}"
        cits = [Citation(doc_id=p.doc_id, quote=p.text, passage_id=p.passage_id, start=p.start, end=p.end) for p in passages]
        self.claims.append(Claim(cid, text, agent, self.cid, polarity, cits))
        return cid


def fundamentals_agent(ctx: Context, book: _ClaimBook) -> AgentView:
    score = 0.0
    ids = []
    weights = {"revenue_growth": 0.025, "profit_growth": 0.02, "margin_change": 0.12,
               "guidance_raised": 0.35, "guidance_cut": 0.35, "demand_healthy": 0.3, "demand_soft": 0.3}
    for it in ctx.fundamentals:
        contrib = weights.get(it.label, 0.0) * (it.value if it.label in ("revenue_growth", "profit_growth", "margin_change") else (1 if it.value > 0 else -1))
        score += contrib
        pol = 1.0 if contrib > 0 else (-1.0 if contrib < 0 else 0.0)
        kind_word = {"FIL": "filing", "TRN": "earnings-call transcript"}.get(it.passage.doc_id.split("-")[0], "document")
        article = "an" if kind_word[0] in "aeiou" else "a"
        ids.append(book.add("fundamentals", f"{ctx.name}: {it.label.replace('_', ' ')} stated in {article} {kind_word}: \"{it.passage.text}\"", pol, [it.passage]))
    stance = math.tanh(score)
    conf = min(1.0, 0.25 * len(ctx.fundamentals))
    if not ctx.fundamentals:
        summary = "No usable filing or transcript figures found; fundamentals give no view."
    else:
        summary = f"Fundamentals read {len(ctx.fundamentals)} figures from filings and calls; net stance {stance:+.2f}."
    return AgentView("fundamentals", "Fundamentals analyst", ctx.company_id, stance, conf, summary, ids)


def price_agent(ctx: Context, book: _ClaimBook) -> AgentView:
    ps = ctx.prices
    ids = []
    if ps.doc is None:
        return AgentView("price_action", "Price-action analyst", ctx.company_id, 0.0, 0.0, "No price history.", [])
    mom = 0.6 * ps.excess_60 + 0.4 * ps.excess_20
    stance = math.tanh(mom / 0.08)
    vol_pen = min(1.0, 0.25 / ps.vol_60) if ps.vol_60 > 0 else 1.0
    conf = 0.8 * vol_pen
    p60 = ps.passages.get("excess60")
    p20 = ps.passages.get("excess20")
    if p60:
        ids.append(book.add("price_action", f"{ctx.name} beat the index by {abs(ps.excess_60) * 100:.1f}% over 60 trading days." if ps.excess_60 >= 0 else f"{ctx.name} lagged the index by {abs(ps.excess_60) * 100:.1f}% over 60 trading days.", _sgn(ps.excess_60), [p60]))
    if p20:
        ids.append(book.add("price_action", f"{ctx.name} beat the index by {abs(ps.excess_20) * 100:.1f}% over the last 20 trading days." if ps.excess_20 >= 0 else f"{ctx.name} lagged the index by {abs(ps.excess_20) * 100:.1f}% over the last 20 trading days.", _sgn(ps.excess_20), [p20]))
    if ps.volume_ratio > 1.5 and "volume" in ps.passages:
        ids.append(book.add("price_action", f"{ctx.name}: volume is {ps.volume_ratio:.2f}x its recent average.", 0.0, [ps.passages["volume"]]))
    summary = f"Momentum: 60-day excess {_pct(ps.excess_60)}, 20-day excess {_pct(ps.excess_20)}; stance {stance:+.2f}."
    return AgentView("price_action", "Price-action analyst", ctx.company_id, stance, conf, summary, ids)


def sentiment_agent(ctx: Context, book: _ClaimBook) -> AgentView:
    num = den = 0.0
    ids = []
    used = 0
    rejected = 0
    for d in ctx.docs:
        if d.kind not in ("news", "social") or d.company_id != ctx.company_id:
            continue
        a = ctx.assessments.get(d.doc_id)
        if a is None:
            continue
        if a.status == "rejected":
            rejected += 1
            continue
        s = lexicon_sentiment(a.clean_text)
        if s == 0.0:
            continue
        w = a.credibility
        num += w * s
        den += w
        used += 1
        p = _best_passage(d, a)
        if p and len(ids) < 4:
            ids.append(book.add("sentiment", f"{ctx.name}: {'positive' if s > 0 else 'negative'} tone in a {d.kind} item ({d.source or d.kind}).", _sgn(s), [p]))
    stance = num / den if den else 0.0
    conf = min(0.7, 0.15 * used) * (den / used if used else 0)
    summary = f"Sentiment from {used} usable feed items (credibility-weighted); {rejected} feed items rejected by the integrity screen; stance {stance:+.2f}."
    return AgentView("sentiment", "News & sentiment analyst", ctx.company_id, _clip(stance), conf, summary, ids)


RATE = [
    (re.compile(r"\b(raise[sd]?|hike[sd]?|increase[sd]?)\b[^.]{0,40}\b(repo\s+rate|policy\s+rate|interest\s+rates?)", re.I), +1),
    (re.compile(r"\b(repo\s+rate|policy\s+rate)\b[^.]{0,40}\b(raise[sd]?|hike[sd]?|increase[sd]?)\b", re.I), +1),
    (re.compile(r"\b(cut|cuts|reduce[sd]?|lower(ed|s)?)\b[^.]{0,40}\b(repo\s+rate|policy\s+rate|interest\s+rates?)", re.I), -1),
    (re.compile(r"\b(repo\s+rate|policy\s+rate)\b[^.]{0,40}\b(cut|reduced|lowered)\b", re.I), -1),
]
UNCHANGED = re.compile(r"\b(kept|keep|held|maintain(ed|s)?)\b[^.]{0,40}\b(repo\s+rate|policy\s+rate)\b[^.]{0,20}\bunchanged|\bunchanged\b[^.]{0,30}\b(repo\s+rate|policy\s+rate)", re.I)
RATE_SENSITIVE = {"Banking": -0.3, "Auto": -0.6, "Cement": -0.5, "Metals": -0.3, "IT Services": 0.0, "Pharma": -0.1,
                  "FMCG": -0.2, "Energy": -0.2}


def macro_rate_signal(macro_docs: list[Document], assessments: dict[str, DocAssessment]) -> tuple[float, list[Passage], str]:
    """+1 = tightening (rate hike), -1 = easing (rate cut), 0 = unchanged/unknown. Uses the latest macro doc."""
    best: tuple[str, float, list[Passage], str] | None = None
    for d in sorted(macro_docs, key=lambda x: x.date):
        a = assessments.get(d.doc_id)
        if a and a.status == "rejected":
            continue
        work = Document(**{**d.to_dict(), "text": a.clean_text if a else d.text})
        for p in split_passages(work):
            if UNCHANGED.search(p.text):
                best = (d.date, 0.0, [p], "policy rate unchanged")
                continue
            for rx, sign in RATE:
                if rx.search(p.text):
                    best = (d.date, float(sign), [p], "rate hike" if sign > 0 else "rate cut")
                    break
    if best is None:
        return 0.0, [], "no policy-rate statement found"
    return best[1], best[2], best[3]


def macro_risk_agent(ctx: Context, book: _ClaimBook) -> AgentView:
    rate, passages, label = macro_rate_signal(ctx.macro_docs, ctx.assessments)
    ids = []
    sens = RATE_SENSITIVE.get(ctx.sector, -0.2)
    macro_stance = rate * sens * (1.0 + max(0.0, ctx.prices.beta - 1.0))
    if passages:
        ids.append(book.add("macro_risk", f"Macro: {label}.", _sgn(macro_stance), passages))
    ps = ctx.prices
    risk_pen = 0.0
    if ps.vol_60 > 0.35:
        risk_pen -= 0.2
    if ps.max_drawdown_120 < -0.2 and "drawdown" in ps.passages:
        risk_pen -= 0.2
        ids.append(book.add("macro_risk", f"{ctx.name}: drawdown of {ps.max_drawdown_120 * 100:.1f}% within 120 trading days.", -1.0, [ps.passages["drawdown"]]))
    stance = _clip(macro_stance + risk_pen)
    conf = 0.5 if passages else 0.3
    summary = f"Macro: {label}; sector {ctx.sector}; volatility {ps.vol_60 * 100:.1f}%; stance {stance:+.2f}."
    return AgentView("macro_risk", "Macro & risk analyst", ctx.company_id, stance, conf, summary, ids)


def skeptic_agent(ctx: Context, book: _ClaimBook, others: list[AgentView]) -> AgentView:
    ids = []
    attacks = []
    rejected = [d for d in ctx.docs if d.company_id == ctx.company_id and ctx.assessments.get(d.doc_id)
                and ctx.assessments[d.doc_id].status == "rejected"]
    flags: dict[str, int] = {}
    for d in rejected:
        for f in ctx.assessments[d.doc_id].flags:
            flags[f] = flags.get(f, 0) + 1
    if rejected:
        attacks.append(f"{len(rejected)} feed items about {ctx.name} were rejected (" +
                       ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(flags.items())) + ")")
    # direction of the rejected noise: bullish rumours/hype vs bearish allegations
    noise = 0.0
    for d in rejected:
        s = lexicon_sentiment(d.text)
        if "fraud_allegation" in ctx.assessments[d.doc_id].flags:
            s = min(s, -0.5)
        if "hype_language" in ctx.assessments[d.doc_id].flags or "coordinated_hype" in ctx.assessments[d.doc_id].flags:
            s = max(s, 0.5)
        if "prompt_injection" in ctx.assessments[d.doc_id].flags:
            s = 0.0  # an injection is not evidence in either direction
        noise += s
    stance = 0.0
    if rejected and noise > 0:
        stance = -0.3  # positive noise was kept out: challenge any bullish lean
    elif rejected and noise < 0:
        stance = 0.3  # negative allegations were kept out: challenge any bearish lean
    conf = min(0.8, 0.25 * len(rejected))
    summary = ("; ".join(attacks) + ". " if attacks else "No manipulation attempts found for this company. ") + \
        ("The rejected items were positive noise, so the skeptic leans against the bullish case." if stance < 0
         else "The rejected items were negative allegations, so the skeptic leans against the bearish case." if stance > 0
         else "No challenge.")
    return AgentView("skeptic", "Skeptic reviewer", ctx.company_id, stance, conf, summary, ids)


JUDGE_WEIGHTS = {"fundamentals": 0.35, "price_action": 0.30, "sentiment": 0.15, "macro_risk": 0.10, "skeptic": 0.10}


def judge(debate: Debate) -> None:
    num = den = 0.0
    for v in debate.views:
        w = JUDGE_WEIGHTS.get(v.agent, 0.1) * (0.3 + 0.7 * v.confidence)
        num += w * v.stance
        den += w
    debate.evidence_score = num / den if den else 0.0
    stances = [v.stance for v in debate.views if v.confidence > 0]
    if len(stances) > 1:
        m = sum(stances) / len(stances)
        debate.disagreement = math.sqrt(sum((s - m) ** 2 for s in stances) / len(stances))
    bulls = [v.role for v in debate.views if v.stance > 0.15]
    bears = [v.role for v in debate.views if v.stance < -0.15]
    if bulls and bears:
        debate.judge_notes.append(f"Disagreement: {', '.join(bulls)} lean positive; {', '.join(bears)} lean negative.")
    elif bulls:
        debate.judge_notes.append(f"Agreement on the positive side: {', '.join(bulls)}.")
    elif bears:
        debate.judge_notes.append(f"Agreement on the negative side: {', '.join(bears)}.")
    else:
        debate.judge_notes.append("No analyst has a strong view.")
    if debate.disagreement > 0.3:
        debate.judge_notes.append("Views are spread out, so the forecast is pulled towards 50%.")


def run_debate(ctx: Context) -> Debate:
    book = _ClaimBook(ctx.company_id)
    views = [fundamentals_agent(ctx, book), price_agent(ctx, book), sentiment_agent(ctx, book), macro_risk_agent(ctx, book)]
    views.append(skeptic_agent(ctx, book, views))
    d = Debate(ctx.company_id, views, book.claims)
    judge(d)
    return d


def _best_passage(d: Document, a: DocAssessment) -> Passage | None:
    work = Document(**{**d.to_dict(), "text": a.clean_text})
    ps = split_passages(work)
    if not ps:
        return None
    return max(ps, key=lambda p: abs(lexicon_sentiment(p.text)) * len(tokens(p.text)) ** 0.5)


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def _sgn(x: float) -> float:
    return 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)
