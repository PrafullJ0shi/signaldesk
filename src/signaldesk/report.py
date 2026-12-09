"""Write desk outputs: JSON, CSV and Markdown reports (forecasts, portfolio, debate, manipulation log)."""
from __future__ import annotations

import csv
import json
from pathlib import Path


def _banner(result: dict) -> str:
    d = result["dataset"]
    if d["synthetic"]:
        return f"> **SYNTHETIC EXAMPLE DATA.** {d['label']}. Figures below are from made-up data and are not results on the official dataset.\n"
    return f"> Dataset: {d['label']}. Cutoff T = {d['cutoff']}.\n"


def forecasts_md(result: dict) -> str:
    lines = ["# Forecasts", "", _banner(result),
             "Each probability is the desk's committed chance that the company beats the index over the next "
             f"{result['forecasts'][0]['horizon_weeks'] if result['forecasts'] else 4} weeks.", "",
             "| Rank | Company | Sector | P(beat index) | Statement | Verified supporting claims |",
             "|---:|---|---|---:|---|---:|"]
    for i, f in enumerate(result["forecasts"], 1):
        lines.append(f"| {i} | {f['name']} | {f['sector']} | {f['probability_beat_index'] * 100:.1f}% | {f['statement']} | {len(f['supporting_claims'])} |")
    lines += ["", result["disclosure"]["en"], ""]
    return "\n".join(lines)


def portfolio_md(result: dict) -> str:
    p = result["portfolio"]
    lim = p["limits"]
    lines = ["# Paper portfolio", "", _banner(result),
             f"Limits: position cap {lim['max_position'] * 100:.0f}%, sector cap {lim['max_sector'] * 100:.0f}%, "
             f"minimum cash {lim['min_cash'] * 100:.0f}%, entry threshold {lim['min_prob'] * 100:.0f}%, "
             f"drawdown stop {lim['max_drawdown'] * 100:.0f}%.", "",
             "| Company | Sector | Weight | P(beat index) | Volatility (ann.) | Why |", "|---|---|---:|---:|---:|---|"]
    for x in p["positions"]:
        lines.append(f"| {x['name']} | {x['sector']} | {x['weight'] * 100:.1f}% | {x['probability'] * 100:.1f}% | {x['volatility'] * 100:.1f}% | {x['rationale']} |")
    lines.append(f"| Cash | | {p['cash'] * 100:.1f}% | | | |")
    lines += ["", "Sector weights: " + (", ".join(f"{k} {v * 100:.1f}%" for k, v in p["sector_weights"].items()) or "none"), "",
              f"Visible-history max drawdown of this allocation: {p['visible_history_max_drawdown'] * 100:.1f}%.", "",
              "| Stress test | Portfolio impact |", "|---|---:|"]
    names = {"market_crash_index_-10%": "Market crash: index -10% (beta-adjusted)",
             "rate_hike_50bp": "Rate hike of 50 bp (sector sensitivities)",
             "manipulation_shock_noisy_names_-8%": "Manipulation shock: names with rejected feed items -8%"}
    for k, v in p["stress_tests"].items():
        lines.append(f"| {names.get(k, k)} | {v * 100:+.2f}% |")
    if p["notes"]:
        lines += ["", "Notes:"] + [f"- {n}" for n in p["notes"]]
    lines += ["", "Paper trades only. " + result["disclosure"]["en"], ""]
    return "\n".join(lines)


def debate_md(result: dict, cid: str) -> str:
    c = result["companies"][cid]
    d = c["debate"]
    lines = [f"# Debate: {c['name']} ({c['sector']})", "", _banner(result), f"**Committed forecast:** {c['forecast']['statement']}.", "",
             "| Agent | Stance (-1..+1) | Confidence | View |", "|---|---:|---:|---|"]
    for v in d["views"]:
        lines.append(f"| {v['role']} | {v['stance']:+.2f} | {v['confidence']:.2f} | {v['summary']} |")
    lines += ["", "Judge:"] + [f"- {n}" for n in d["judge_notes"]]
    lines += ["", "## Claims and citations", "", "| Claim | Agent | Status | Cited document | Quoted passage |", "|---|---|---|---|---|"]
    for cl in d["claims"]:
        for ct in cl["citations"] or [{"doc_id": "", "quote": ""}]:
            q = ct["quote"].replace("|", "/").replace("\u200b", "")
            lines.append(f"| {cl['text'].replace('|', '/')} | {cl['agent']} | {cl['status']}{(': ' + cl['reject_reason']) if cl['reject_reason'] else ''} | {ct['doc_id']} | \"{q}\" |")
    if c["manipulation"]:
        lines += ["", "## Feed items screened for this company", "", "| Document | Status | Flags | Reason |", "|---|---|---|---|"]
        for m in c["manipulation"]:
            lines.append(f"| {m['doc_id']} | {m['status']} | {', '.join(m['flags'])} | {'; '.join(m['reasons']).replace('|', '/')} |")
    lines += ["", "## Plain-language explanation (English)", "", c["explanation_en"], "",
              "## सरल भाषा में (हिन्दी)", "", c["explanation_hi"], ""]
    return "\n".join(lines)


def integrity_md(result: dict) -> str:
    lines = ["# Manipulation and integrity log", "", _banner(result),
             "| Document | Company | Kind | Origin | Status | Flags | Reasons |", "|---|---|---|---|---|---|---|"]
    for m in result["integrity_log"]:
        lines.append(f"| {m['doc_id']} | {m['company_id']} | {m['kind']} | {m['origin']} | {m['status']} | {', '.join(m['flags'])} | {'; '.join(m['reasons']).replace('|', '/')} |")
    lines.append("")
    return "\n".join(lines)


def write_outputs(result: dict, out: Path) -> list[Path]:
    out = Path(out)
    (out / "debates").mkdir(parents=True, exist_ok=True)
    written = []

    def w(p: Path, text: str):
        p.write_text(text, encoding="utf-8")
        written.append(p)

    w(out / "desk_result.json", json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    w(out / "forecasts.md", forecasts_md(result))
    w(out / "portfolio.md", portfolio_md(result))
    w(out / "integrity_log.md", integrity_md(result))
    with (out / "forecasts.csv").open("w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["company_id", "name", "sector", "probability_beat_index", "statement"])
        for x in result["forecasts"]:
            wr.writerow([x["company_id"], x["name"], x["sector"], x["probability_beat_index"], x["statement"]])
    written.append(out / "forecasts.csv")
    with (out / "portfolio.csv").open("w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["company_id", "name", "sector", "weight", "probability_beat_index"])
        for x in result["portfolio"]["positions"]:
            wr.writerow([x["company_id"], x["name"], x["sector"], x["weight"], x["probability"]])
        wr.writerow(["CASH", "Cash", "", result["portfolio"]["cash"], ""])
    written.append(out / "portfolio.csv")
    for cid in result["companies"]:
        w(out / "debates" / f"{cid}.md", debate_md(result, cid))
    return written
