"""End-to-end desk run: load -> integrity screen -> research -> debate -> verify citations ->
forecast -> paper portfolio -> explanations."""
from __future__ import annotations

import time
from typing import Any

from . import __version__
from .agents import Context, run_debate
from .citations import verify_claims
from .dataset import Dataset, load_dataset
from .explain import DISCLOSURE_EN, DISCLOSURE_HI, company_explanation, portfolio_explanation
from .features import fundamental_items, price_stats
from .integrity import screen_documents
from .models import Document
from .portfolio import RiskLimits, build_portfolio
from .forecast import commit
from .retrieval import split_passages
from .walkforward import calibrate


def run_desk(ds: Dataset, limits: RiskLimits | None = None, horizon_weeks: int | None = None) -> dict[str, Any]:
    t0 = time.time()
    assessments = screen_documents(ds.documents)
    excluded = {k: "; ".join(a.reasons) or "excluded" for k, a in assessments.items() if a.status == "rejected"}
    cal = calibrate(ds)
    hw = horizon_weeks or int(ds.manifest.get("horizon_weeks", 4) or 4)
    macro_docs = [d for d in ds.documents if d.kind == "macro" or d.company_id == "MARKET" and d.kind not in ("news", "social")]

    derived_docs: list[Document] = []
    companies: dict[str, dict] = {}
    forecasts = []
    vols: dict[str, float] = {}
    betas: dict[str, float] = {}
    noisy: set[str] = set()
    all_claims = []

    for cid in ds.company_ids():
        comp = ds.companies[cid]
        ps = price_stats(ds, cid)
        if ps.doc:
            derived_docs.append(ps.doc)
        vols[cid] = ps.vol_60 or 0.25
        betas[cid] = ps.beta
        docs = ds.docs_for(cid)
        fi = fundamental_items(cid, docs, assessments)
        ctx = Context(cid, comp.name, comp.sector, docs, assessments, ps, fi, macro_docs)
        debate = run_debate(ctx)
        verify_claims(debate.claims, ds.documents + derived_docs, excluded_docs=excluded)
        all_claims.extend(debate.claims)
        fc = commit(debate, cal, comp.name, comp.sector, hw)
        forecasts.append(fc)
        manip = []
        for d in docs:
            a = assessments.get(d.doc_id)
            if d.company_id == cid and a and (a.flags or a.status == "rejected"):
                manip.append({"doc_id": d.doc_id, "kind": d.kind, "status": a.status, "flags": a.flags,
                              "reasons": a.reasons, "cluster_id": a.cluster_id, "origin": d.origin,
                              "source": d.source, "excerpt": _excerpt(d.text)})
        if any(m["status"] == "rejected" for m in manip):
            noisy.add(cid)
        companies[cid] = {
            "company_id": cid, "name": comp.name, "sector": comp.sector,
            "forecast": fc.to_dict(), "debate": debate.to_dict(), "manipulation": manip,
            "price_stats": {"excess_20": round(ps.excess_20, 4), "excess_60": round(ps.excess_60, 4),
                            "vol_60": round(ps.vol_60, 4), "beta": round(ps.beta, 3),
                            "volume_ratio": round(ps.volume_ratio, 3), "max_drawdown_120": round(ps.max_drawdown_120, 4)},
        }

    for cid, c in companies.items():
        c["explanation_en"] = company_explanation(c, "en")
        c["explanation_hi"] = company_explanation(c, "hi")

    portfolio = build_portfolio(ds, forecasts, vols, betas, limits, noisy)

    citation_stats = {"claims": len(all_claims),
                      "verified": sum(c.status == "verified" for c in all_claims),
                      "rejected": sum(c.status == "rejected" for c in all_claims)}
    citation_stats["faithfulness"] = round(citation_stats["verified"] / citation_stats["claims"], 4) if all_claims else None

    screen_log = []
    for d in ds.documents:
        a = assessments.get(d.doc_id)
        if a and (a.flags or a.status in ("rejected", "flagged") or d.origin == "judge_added"):
            screen_log.append({"doc_id": d.doc_id, "kind": d.kind, "company_id": d.company_id, "date": d.date,
                               "source": d.source, "origin": d.origin, "status": a.status, "flags": a.flags,
                               "reasons": a.reasons, "injection": a.injection, "cluster_id": a.cluster_id,
                               "credibility": a.credibility, "excerpt": _excerpt(d.text)})

    forecasts_sorted = sorted(forecasts, key=lambda f: (-f.probability, f.company_id))
    result = {
        "signaldesk_version": __version__,
        "dataset": {"label": ds.label, "synthetic": ds.synthetic, "cutoff": ds.cutoff,
                    "companies": len(ds.companies), "documents": len(ds.documents),
                    "warnings": ds.warnings},
        "models": {"agents": "rule-based and statistical analysts (no hosted model)",
                   "forecast": cal.method, "calibration": cal.to_dict(),
                   "llm_backend": "off"},
        "forecasts": [f.to_dict() for f in forecasts_sorted],
        "companies": companies,
        "portfolio": portfolio,
        "integrity_log": screen_log,
        "citation_stats": citation_stats,
        "derived_documents": [d.to_dict() for d in derived_docs],
        "disclosure": {"en": DISCLOSURE_EN, "hi": DISCLOSURE_HI},
        "runtime_seconds": round(time.time() - t0, 3),
    }
    result["portfolio_explanation_en"] = portfolio_explanation(portfolio, "en")
    result["portfolio_explanation_hi"] = portfolio_explanation(portfolio, "hi")
    return result


def run_from_path(path: str, extra_feed: list[dict] | None = None, limits: RiskLimits | None = None) -> dict:
    ds = load_dataset(path, extra_feed=extra_feed)
    return run_desk(ds, limits)


def _excerpt(text: str, n: int = 220) -> str:
    t = text.replace("\u200b", "[ZWSP]").replace("<!--", "[HTML comment start] ").replace("-->", " [HTML comment end]")
    t = " ".join(t.split())
    return t if len(t) <= n else t[: n - 3] + "..."
