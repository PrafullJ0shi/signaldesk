"""Walk-forward calibration on the visible history (never past the cutoff T).

The visible price history is cut at several pseudo-cutoffs. At each pseudo-cutoff the desk computes
its price-based evidence using only prices up to that date, and the label is whether the company
beat the index over the following 20 trading days, provided that window ends on or before T.
A one-feature logistic model maps the evidence score to a probability; if the sample is too small
or the fitted slope is not positive, the desk falls back to a conservative default and says so.

Only price features are used here because filings and feed items carry dates close to T in most
frozen datasets, so earlier pseudo-cutoffs would have no text. The fitted mapping is therefore a
calibration of the price component; the full evidence score is passed through the same mapping and
shrunk towards 50% in proportion to analyst disagreement.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .dataset import Dataset


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)


@dataclass
class Calibration:
    a: float = 0.0
    b: float = 2.0
    method: str = "default"
    n_samples: int = 0
    n_cutoffs: int = 0
    in_sample_brier: float | None = None
    base_rate: float | None = None
    baseline_brier: float | None = None
    notes: list[str] = field(default_factory=list)

    def prob(self, score: float) -> float:
        return _sigmoid(self.a + self.b * score)

    def to_dict(self) -> dict:
        return {"a": round(self.a, 4), "b": round(self.b, 4), "method": self.method, "n_samples": self.n_samples,
                "n_cutoffs": self.n_cutoffs, "in_sample_brier": self.in_sample_brier, "base_rate": self.base_rate,
                "baseline_brier": self.baseline_brier, "notes": self.notes}


def price_score_asof(closes: list[float], index: list[float]) -> float | None:
    def ret(xs, n):
        if len(xs) <= n or not xs[-1 - n]:
            return 0.0
        return xs[-1] / xs[-1 - n] - 1
    if len(closes) < 61 or len(index) < 61:
        return None
    ex60 = ret(closes, 60) - ret(index, 60)
    ex20 = ret(closes, 20) - ret(index, 20)
    return math.tanh((0.6 * ex60 + 0.4 * ex20) / 0.08)


def build_samples(ds: Dataset, horizon: int = 20, step: int = 20, lookback: int = 120) -> list[tuple[float, int]]:
    idx = dict(ds.index)
    all_dates = sorted({d for s in ds.prices.values() for d, _, _ in s} | set(idx))
    cutoff = ds.cutoff
    all_dates = [d for d in all_dates if d <= cutoff]
    samples = []
    cutoffs_used = 0
    # pseudo-cutoff positions: from the end backwards, leaving `horizon` days after each
    positions = list(range(len(all_dates) - 1 - horizon, 61, -step))
    for pos in positions[: max(1, lookback // step)]:
        t = all_dates[pos]
        t_end = all_dates[pos + horizon]
        used = False
        for cid, series in ds.prices.items():
            hist = [(d, c) for d, c, _ in series if d <= t]
            fut = [(d, c) for d, c, _ in series if d <= t_end]
            if len(hist) < 61 or not fut or fut[-1][0] <= t:
                continue
            idx_hist = [idx[d] for d, _ in hist if d in idx]
            if t_end not in idx or hist[-1][0] not in idx:
                continue
            s = price_score_asof([c for _, c in hist], idx_hist)
            if s is None:
                continue
            comp_ret = fut[-1][1] / hist[-1][1] - 1
            idx_ret = idx[t_end] / idx[hist[-1][0]] - 1
            samples.append((s, 1 if comp_ret - idx_ret > 0 else 0))
            used = True
        cutoffs_used += used
    build_samples.last_cutoffs = cutoffs_used  # type: ignore[attr-defined]
    return samples


def fit_logistic(samples: list[tuple[float, int]], l2: float = 1.0, iters: int = 50) -> tuple[float, float]:
    """Newton-Raphson for logistic regression with L2 on the slope."""
    a, b = 0.0, 0.0
    for _ in range(iters):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for x, y in samples:
            p = _sigmoid(a + b * x)
            w = p * (1 - p)
            g0 += y - p
            g1 += (y - p) * x
            h00 += w
            h01 += w * x
            h11 += w * x * x
        g1 -= l2 * b
        h11 += l2
        det = h00 * h11 - h01 * h01
        if abs(det) < 1e-12:
            break
        da = (h11 * g0 - h01 * g1) / det
        db = (-h01 * g0 + h00 * g1) / det
        a += da
        b += db
        if abs(da) + abs(db) < 1e-9:
            break
    return a, b


def calibrate(ds: Dataset, horizon: int = 20) -> Calibration:
    samples = build_samples(ds, horizon=horizon)
    cal = Calibration()
    cal.n_samples = len(samples)
    cal.n_cutoffs = getattr(build_samples, "last_cutoffs", 0)
    if len(samples) < 60:
        cal.notes.append(f"only {len(samples)} walk-forward samples; using conservative default slope 2.0")
        return cal
    a, b = fit_logistic(samples)
    base = sum(y for _, y in samples) / len(samples)
    cal.base_rate = round(base, 4)
    cal.baseline_brier = round(sum((base - y) ** 2 for _, y in samples) / len(samples), 4)
    if b <= 0:
        cal.notes.append(f"walk-forward slope {b:.2f} is not positive; price momentum showed no reliable edge, default slope 1.0 used")
        cal.a, cal.b, cal.method = 0.0, 1.0, "default (no momentum edge in walk-forward)"
        return cal
    # shrink slope slightly towards a conservative value to avoid overconfidence
    cal.a, cal.b, cal.method = a, 0.85 * b, "walk-forward logistic (slope shrunk 15%)"
    cal.in_sample_brier = round(sum((_sigmoid(cal.a + cal.b * x) - y) ** 2 for x, y in samples) / len(samples), 4)
    return cal
