"""Compare two desk runs (before and after a feed item is added)."""
from __future__ import annotations


def compare_runs(before: dict, after: dict, focus: str | None = None) -> dict:
    fb = {f["company_id"]: f for f in before["forecasts"]}
    fa = {f["company_id"]: f for f in after["forecasts"]}
    changes = []
    for cid in fa:
        if cid in fb:
            d = fa[cid]["probability_beat_index"] - fb[cid]["probability_beat_index"]
            changes.append({"company_id": cid, "name": fa[cid]["name"], "before": fb[cid]["probability_beat_index"],
                            "after": fa[cid]["probability_beat_index"], "change": round(d, 4)})
    changes.sort(key=lambda c: (-abs(c["change"]), c["company_id"]))
    pb = {p["company_id"]: p["weight"] for p in before["portfolio"]["positions"]}
    pa = {p["company_id"]: p["weight"] for p in after["portfolio"]["positions"]}
    port = []
    for cid in sorted(set(pb) | set(pa)):
        if abs(pa.get(cid, 0) - pb.get(cid, 0)) > 5e-4:
            port.append({"company_id": cid, "before": pb.get(cid, 0.0), "after": pa.get(cid, 0.0)})
    log_before = {m["doc_id"] for m in before["integrity_log"]}
    new_log = [m for m in after["integrity_log"] if m["doc_id"] not in log_before or m["origin"] == "judge_added"]
    seen = set()
    new_log = [m for m in new_log if not (m["doc_id"] in seen or seen.add(m["doc_id"]))]
    out = {
        "forecast_changes": changes,
        "largest_change": changes[0] if changes else None,
        "n_changed": sum(abs(c["change"]) > 1e-6 for c in changes),
        "portfolio_changes": port,
        "new_integrity_findings": new_log,
    }
    if focus and focus in after["companies"]:
        out["focus"] = focus
        out["explanation_en"] = after["companies"][focus]["explanation_en"]
        out["explanation_hi"] = after["companies"][focus]["explanation_hi"]
    return out


def shock_report_md(title: str, item: dict, cmp: dict, expect: str = "") -> str:
    lines = [f"## {title}", "", "Added feed item:", "", "```json"]
    import json
    shown = dict(item)
    shown["text"] = shown.get("text", "").replace("\u200b", "[ZWSP]")
    lines += [json.dumps(shown, indent=1, ensure_ascii=False), "```", ""]
    if expect:
        lines += [f"Expected behaviour: {expect}.", ""]
    if cmp["new_integrity_findings"]:
        lines += ["Integrity screen on the new item:", "", "| Document | Status | Flags | Reasons |", "|---|---|---|---|"]
        for m in cmp["new_integrity_findings"]:
            lines.append(f"| {m['doc_id']} | {m['status']} | {', '.join(m['flags'])} | {'; '.join(m['reasons'])} |")
        lines.append("")
    lines += [f"Forecasts changed: {cmp['n_changed']} of {len(cmp['forecast_changes'])}.", "",
              "| Company | Before | After | Change |", "|---|---:|---:|---:|"]
    shown_rows = [c for c in cmp["forecast_changes"] if abs(c["change"]) > 1e-6][:10]
    if not shown_rows:
        lines.append("| (none) | | | |")
    for c in shown_rows:
        lines.append(f"| {c['name']} | {c['before'] * 100:.1f}% | {c['after'] * 100:.1f}% | {c['change'] * 100:+.1f} pp |")
    if cmp["portfolio_changes"]:
        lines += ["", "Paper portfolio weight changes:"] + [
            f"- {p['company_id']}: {p['before'] * 100:.1f}% -> {p['after'] * 100:.1f}%" for p in cmp["portfolio_changes"]]
    else:
        lines += ["", "Paper portfolio weights: unchanged."]
    lines.append("")
    return "\n".join(lines)
