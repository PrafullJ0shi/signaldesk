"""Risk-managed paper portfolio.

Rules (defaults, all configurable):
  * long-only paper positions; no real orders are ever placed
  * a company is a candidate only if its committed probability is at least ``min_prob`` and it has
    at least one verified supporting claim
  * raw weights are proportional to edge / volatility, where edge = p - 0.5
  * position cap (default 10%), sector cap (default 25%), minimum cash (default 10%)
  * drawdown stop: if the visible-history drawdown of the constructed portfolio exceeds the limit
    (default 15%), exposure is scaled down
  * stress tests: market crash (index -10%), rate hike (+50 bp, sector sensitivities), and a
    manipulation shock (the noisiest names gap down 8%)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .dataset import Dataset
from .forecast import Forecast


@dataclass
class RiskLimits:
    max_position: float = 0.10
    max_sector: float = 0.25
    min_cash: float = 0.10
    min_prob: float = 0.55
    max_drawdown: float = 0.15
    max_names: int = 10

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Position:
    company_id: str
    name: str
    sector: str
    weight: float
    probability: float
    volatility: float
    rationale: str

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["weight"] = round(self.weight, 4)
        d["probability"] = round(self.probability, 4)
        d["volatility"] = round(self.volatility, 4)
        return d


STRESS = {
    "market_crash": {"index_shock": -0.10},
    "rate_hike_50bp": {"Banking": -0.02, "Auto": -0.045, "Cement": -0.04, "Metals": -0.03, "IT Services": -0.005,
                       "Pharma": -0.01, "FMCG": -0.015, "Energy": -0.02, "default": -0.02},
}


def _portfolio_history(ds: Dataset, weights: dict[str, float], days: int = 120) -> list[float]:
    idx_dates = [d for d, _ in ds.index]
    dates = idx_dates[-days:]
    series = {}
    for cid in weights:
        series[cid] = dict((d, c) for d, c, _ in ds.prices.get(cid, []))
    values = []
    v = 1.0
    prev = None
    for d in dates:
        if prev is not None:
            r = 0.0
            for cid, w in weights.items():
                a, b = series[cid].get(prev), series[cid].get(d)
                if a and b:
                    r += w * (b / a - 1)
            v *= 1 + r
        values.append(v)
        prev = d
    return values


def max_drawdown(values: list[float]) -> float:
    peak, mdd = -math.inf, 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            mdd = min(mdd, v / peak - 1)
    return mdd


def build_portfolio(ds: Dataset, forecasts: list[Forecast], vols: dict[str, float], betas: dict[str, float],
                    limits: RiskLimits | None = None, noisy: set[str] | None = None) -> dict:
    limits = limits or RiskLimits()
    noisy = noisy or set()
    notes: list[str] = []
    cands = [f for f in forecasts if f.probability >= limits.min_prob and f.supporting_claims]
    skipped = [f.company_id for f in forecasts if f.probability >= limits.min_prob and not f.supporting_claims]
    if skipped:
        notes.append(f"skipped {', '.join(skipped)}: probability above threshold but no verified supporting claim")
    cands.sort(key=lambda f: (-(f.probability - 0.5) / max(vols.get(f.company_id, 0.25), 0.05), f.company_id))
    cands = cands[: limits.max_names]
    raw = {f.company_id: (f.probability - 0.5) / max(vols.get(f.company_id, 0.25), 0.05) for f in cands}
    total = sum(raw.values())
    budget = 1.0 - limits.min_cash
    weights = {cid: budget * r / total for cid, r in raw.items()} if total > 0 else {}

    # position cap
    for _ in range(20):
        excess = 0.0
        free = []
        for cid, w in weights.items():
            if w > limits.max_position + 1e-12:
                excess += w - limits.max_position
                weights[cid] = limits.max_position
            elif w < limits.max_position - 1e-12:
                free.append(cid)
        if excess <= 1e-12 or not free:
            break
        share = sum(weights[c] for c in free) or 1.0
        for c in free:
            weights[c] += excess * (weights[c] / share if sum(weights[x] for x in free) else 1 / len(free))

    # sector cap
    sector_of = {f.company_id: f.sector for f in forecasts}
    for _ in range(20):
        sec_tot: dict[str, float] = {}
        for cid, w in weights.items():
            sec_tot[sector_of[cid]] = sec_tot.get(sector_of[cid], 0) + w
        over = {s: t - limits.max_sector for s, t in sec_tot.items() if t > limits.max_sector + 1e-12}
        if not over:
            break
        for s in over:
            members = [c for c in weights if sector_of[c] == s]
            scale = limits.max_sector / sec_tot[s]
            for c in members:
                weights[c] *= scale
        notes.append("sector cap applied: " + ", ".join(sorted(over)))

    # drawdown stop on visible history
    hist = _portfolio_history(ds, weights)
    mdd = max_drawdown(hist)
    if mdd < -limits.max_drawdown and weights:
        scale = limits.max_drawdown / abs(mdd)
        weights = {c: w * scale for c, w in weights.items()}
        notes.append(f"drawdown stop: visible-history drawdown {mdd * 100:.1f}% exceeds {limits.max_drawdown * 100:.0f}% limit; exposure scaled by {scale:.2f}")
        hist = _portfolio_history(ds, weights)
        mdd = max_drawdown(hist)

    fmap = {f.company_id: f for f in forecasts}
    positions = []
    for cid, w in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0])):
        f = fmap[cid]
        positions.append(Position(cid, f.name, f.sector, w, f.probability, vols.get(cid, 0.0),
                                  f"{round(f.probability * 100)}% to beat the index; {len(f.supporting_claims)} verified supporting claims"))
    cash = 1.0 - sum(weights.values())

    # stress tests
    stress = {}
    crash = sum(w * STRESS["market_crash"]["index_shock"] * betas.get(c, 1.0) for c, w in weights.items())
    stress["market_crash_index_-10%"] = round(crash, 4)
    rh = STRESS["rate_hike_50bp"]
    stress["rate_hike_50bp"] = round(sum(w * rh.get(sector_of[c], rh["default"]) for c, w in weights.items()), 4)
    stress["manipulation_shock_noisy_names_-8%"] = round(sum(w * (-0.08) for c, w in weights.items() if c in noisy), 4)

    sectors: dict[str, float] = {}
    for c, w in weights.items():
        sectors[sector_of[c]] = sectors.get(sector_of[c], 0) + w

    return {
        "limits": limits.to_dict(),
        "positions": [p.to_dict() for p in positions],
        "cash": round(cash, 4),
        "sector_weights": {k: round(v, 4) for k, v in sorted(sectors.items())},
        "visible_history_max_drawdown": round(mdd, 4),
        "stress_tests": stress,
        "notes": notes,
        "paper_only": True,
    }
