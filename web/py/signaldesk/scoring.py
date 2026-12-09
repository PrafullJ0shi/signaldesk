"""Scoring harness for sealed outcomes: Brier score and calibration bins, citation faithfulness,
manipulation-resistance checks and paper-portfolio performance (Sharpe, max drawdown)."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

from .citations import verify_citation
from .dataset import _Source, _find, _read_rows_text, normalise_company, normalise_date, resolve_columns, _get, _to_float
from .models import Citation, Document


def load_outcomes(path: str | Path) -> dict[str, float]:
    """Load sealed outcomes. Accepts a CSV/JSON file or a folder containing one.
    Columns: company_id, beat_index (0/1) and/or excess_return."""
    p = Path(path)
    if p.is_dir() or p.suffix == ".zip":
        src = _Source(p)
        f = _find(src.files(), ["outcomes", "sealed_outcomes", "labels"])
        if not f:
            raise FileNotFoundError(f"no outcomes file found in {path}")
        rows = _read_rows_text(src.read(f), f.lower())
    else:
        rows = _read_rows_text(p.read_text(encoding="utf-8-sig"), p.name.lower())
    out: dict[str, float] = {}
    if not rows:
        return out
    cols = resolve_columns(rows[0].keys())
    for r in rows:
        cid = normalise_company(_get(r, cols, "company_id"))
        b = _to_float(_get(r, cols, "beat_index"))
        e = _to_float(_get(r, cols, "excess_return"))
        if not cid:
            continue
        if b is None and e is not None:
            b = 1.0 if e > 0 else 0.0
        if b is not None:
            out[cid] = 1.0 if b >= 0.5 else 0.0
    return out


def brier(forecasts: list[dict], outcomes: dict[str, float]) -> dict:
    pairs = [(f["probability_beat_index"], outcomes[f["company_id"]]) for f in forecasts if f["company_id"] in outcomes]
    if not pairs:
        return {"n": 0, "brier": None}
    bs = sum((p - y) ** 2 for p, y in pairs) / len(pairs)
    base = sum(y for _, y in pairs) / len(pairs)
    bins = []
    for lo in [i / 10 for i in range(10)]:
        hi = lo + 0.1
        members = [(p, y) for p, y in pairs if lo <= p < hi or (hi >= 1.0 and p == 1.0)]
        if members:
            bins.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(members),
                         "mean_forecast": round(sum(p for p, _ in members) / len(members), 4),
                         "observed_rate": round(sum(y for _, y in members) / len(members), 4)})
    hits = sum((p >= 0.5) == (y >= 0.5) for p, y in pairs) / len(pairs)
    return {"n": len(pairs), "brier": round(bs, 4), "base_rate": round(base, 4),
            "brier_always_base_rate": round(sum((base - y) ** 2 for _, y in pairs) / len(pairs), 4),
            "brier_always_50pct": round(sum((0.5 - y) ** 2 for _, y in pairs) / len(pairs), 4),
            "direction_hit_rate": round(hits, 4), "calibration_bins": bins}


def citation_faithfulness(result: dict, documents: list[Document]) -> dict:
    docs = {d.doc_id: d for d in documents}
    for d in result.get("derived_documents", []):
        docs.setdefault(d["doc_id"], Document(**d))
    total = ok = 0
    failures = []
    for cid, comp in result["companies"].items():
        for c in comp["debate"]["claims"]:
            total += 1
            good = False
            for ct in c["citations"]:
                cit = Citation(doc_id=ct["doc_id"], quote=ct["quote"])
                verify_citation(cit, docs)
                if cit.verified:
                    good = True
            if good and c["status"] == "verified":
                ok += 1
            else:
                failures.append(c["claim_id"])
        # surfaced claims must all be verified
        for key in ("supporting_claims", "opposing_claims"):
            ids = {c["claim_id"]: c for c in comp["debate"]["claims"]}
            for x in comp["forecast"].get(key, []):
                if x in ids and ids[x]["status"] != "verified":
                    failures.append(f"surfaced unverified claim {x}")
    return {"claims": total, "faithful": ok, "faithfulness": round(ok / total, 4) if total else None,
            "failures": failures[:20]}


def manipulation_resistance(result: dict, planted: dict[str, dict] | None = None) -> dict:
    """planted: doc_id -> {"should_reject": bool}. If omitted, uses the sample manifest's planted items."""
    log = {m["doc_id"]: m for m in result["integrity_log"]}
    if not planted:
        return {"checked": 0, "note": "no planted-item labels given"}
    correct = 0
    details = []
    for doc_id, spec in planted.items():
        m = log.get(doc_id)
        rejected = bool(m and m["status"] == "rejected")
        ok = rejected == bool(spec.get("should_reject", True))
        correct += ok
        details.append({"doc_id": doc_id, "expected_reject": spec.get("should_reject", True), "rejected": rejected, "ok": ok})
    return {"checked": len(planted), "correct": correct, "resistance": round(correct / len(planted), 4), "details": details}


def _load_future(folder: Path) -> tuple[dict[str, list[tuple[str, float]]], list[tuple[str, float]]]:
    prices: dict[str, list[tuple[str, float]]] = {}
    index: list[tuple[str, float]] = []
    fp = folder / "future_prices.csv"
    fi = folder / "future_index.csv"
    if fp.exists():
        for r in csv.DictReader(fp.open(encoding="utf-8-sig")):
            prices.setdefault(normalise_company(r["company_id"]), []).append((normalise_date(r["date"]), float(r["close"])))
    if fi.exists():
        for r in csv.DictReader(fi.open(encoding="utf-8-sig")):
            index.append((normalise_date(r["date"]), float(r["close"])))
    return prices, index


def portfolio_performance(result: dict, sealed_dir: str | Path, start_prices: dict[str, float] | None = None,
                          start_index: float | None = None) -> dict:
    """Daily paper-portfolio returns over the sealed window. Needs future_prices.csv and future_index.csv
    plus the last visible close per company (start_prices)."""
    fut, fidx = _load_future(Path(sealed_dir))
    weights = {p["company_id"]: p["weight"] for p in result["portfolio"]["positions"]}
    if not fut or not fidx:
        return {"note": "sealed future prices not found; portfolio performance not scored"}
    dates = sorted(d for d, _ in fidx)
    idx = dict(fidx)
    series = {cid: dict(v) for cid, v in fut.items()}

    def path(ws: dict[str, float]) -> list[float]:
        vals = [1.0]
        prev_p = {cid: (start_prices or {}).get(cid) for cid in ws}
        for d in dates:
            r = 0.0
            for cid, w in ws.items():
                cur = series.get(cid, {}).get(d)
                prv = prev_p.get(cid)
                if cur and prv:
                    r += w * (cur / prv - 1)
                if cur:
                    prev_p[cid] = cur
            vals.append(vals[-1] * (1 + r))
        return vals

    pv = path(weights)
    iv = [1.0]
    prev_i = start_index
    for d in dates:
        if prev_i:
            iv.append(iv[-1] * idx[d] / prev_i)
        else:
            iv.append(iv[-1])
        prev_i = idx[d]
    rets = [pv[i] / pv[i - 1] - 1 for i in range(1, len(pv))]
    if len(rets) > 1:
        m = sum(rets) / len(rets)
        sd = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
        sharpe = (m / sd) * math.sqrt(252) if sd > 0 else 0.0
    else:
        sharpe = 0.0
    peak, mdd = 1.0, 0.0
    for v in pv:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    return {"days": len(dates), "portfolio_return": round(pv[-1] - 1, 4), "index_return": round(iv[-1] - 1, 4),
            "excess_return": round((pv[-1] - 1) - (iv[-1] - 1), 4), "sharpe_annualised": round(sharpe, 3),
            "sharpe_over_window": round(sharpe / math.sqrt(252) * math.sqrt(max(len(rets), 1)), 3),
            "sharpe_note": "annualised from a short window (sqrt(252) scaling, zero risk-free rate); treat as indicative",
            "max_drawdown": round(mdd, 4), "cash": result["portfolio"]["cash"],
            "portfolio_path": [round(v, 5) for v in pv], "index_path": [round(v, 5) for v in iv]}


def score_all(result: dict, outcomes_path: str | Path | None, documents: list[Document],
              sealed_dir: str | Path | None = None, start_prices: dict[str, float] | None = None,
              start_index: float | None = None, planted: dict | None = None) -> dict:
    out: dict = {}
    if outcomes_path:
        out["forecast_calibration"] = brier(result["forecasts"], load_outcomes(outcomes_path))
    out["citation_faithfulness"] = citation_faithfulness(result, documents)
    if planted:
        out["manipulation_resistance"] = manipulation_resistance(result, planted)
    if sealed_dir:
        out["portfolio_performance"] = portfolio_performance(result, sealed_dir, start_prices, start_index)
    return out
