"""Command-line interface: ``desk <command>``."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import __version__

DEFAULT_SAMPLE = Path("data/sample")


def _load_added(paths: list[str] | None, texts: list[str] | None, company: str | None, kind: str | None,
                source_type: str | None) -> list[dict]:
    items: list[dict] = []
    for p in paths or []:
        obj = json.loads(Path(p).read_text(encoding="utf-8"))
        items.extend(obj if isinstance(obj, list) else [obj])
    for i, t in enumerate(texts or []):
        item = {"doc_id": f"ADDED-{i + 1}", "text": t, "kind": kind or "news", "company_id": company or "",
                "source_type": source_type or ""}
        items.append(item)
    return items


def _print_summary(result: dict, top: int = 10) -> None:
    d = result["dataset"]
    print(f"Dataset: {d['label']}")
    print(f"Cutoff T: {d['cutoff']} | companies: {d['companies']} | documents: {d['documents']}")
    cs = result["citation_stats"]
    print(f"Claims: {cs['claims']} | verified citations: {cs['verified']} | rejected as unsourced: {cs['rejected']}")
    print()
    print(f"{'Company':<14}{'Sector':<14}{'P(beat)':>8}  Statement")
    for f in result["forecasts"][:top]:
        print(f"{f['name']:<14}{f['sector']:<14}{f['probability_beat_index'] * 100:>7.1f}%  {f['statement']}")
    print()
    print("Paper portfolio:")
    for p in result["portfolio"]["positions"]:
        print(f"  {p['name']:<14}{p['sector']:<14}{p['weight'] * 100:>6.1f}%   P={p['probability'] * 100:.1f}%")
    print(f"  {'Cash':<28}{result['portfolio']['cash'] * 100:>6.1f}%")
    print()
    print(result["disclosure"]["en"])


def cmd_sample(a) -> int:
    from .synthetic import generate
    m = generate(Path(a.out), seed=a.seed)
    print(f"Wrote SYNTHETIC example dataset to {a.out} (seed {m['seed']}, cutoff {m['cutoff']}).")
    print("Planted manipulation:", json.dumps(m["planted"]))
    return 0


def cmd_ingest(a) -> int:
    from .dataset import load_dataset
    src = Path(a.path)
    if not src.exists():
        print(f"error: {src} not found", file=sys.stderr)
        return 2
    ds = load_dataset(src)
    out = Path(a.out)
    if out.exists() and any(out.iterdir()) and not a.force:
        print(f"error: {out} is not empty (use --force to replace)", file=sys.stderr)
        return 2
    if out.exists() and a.force:
        shutil.rmtree(out)
    if src.is_dir():
        shutil.copytree(src, out)
    else:
        import zipfile
        out.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(src) as z:
            z.extractall(out)
    man_path = out / "manifest.json"
    manifest = json.loads(man_path.read_text(encoding="utf-8")) if man_path.exists() else {}
    manifest.setdefault("synthetic", False)
    manifest.setdefault("label", "provided dataset" if not manifest.get("synthetic") else manifest.get("label"))
    if a.cutoff:
        manifest["cutoff"] = a.cutoff
    if a.synthetic:
        manifest["synthetic"] = True
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    from collections import Counter
    kinds = Counter(d.kind for d in ds.documents)
    print(f"Ingested {src} -> {out}")
    print(f"  companies: {len(ds.companies)} | price series: {len(ds.prices)} | index points: {len(ds.index)}")
    print(f"  documents: {len(ds.documents)} " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
    print(f"  cutoff T: {ds.cutoff} | synthetic: {bool(manifest.get('synthetic'))}")
    for w in ds.warnings:
        print(f"  warning: {w}")
    print(f"Next: desk run --data {out}")
    return 0


def cmd_run(a) -> int:
    from .dataset import load_dataset
    from .pipeline import run_desk
    from .portfolio import RiskLimits
    from .report import write_outputs
    added = _load_added(a.add_feed, a.add_text, a.company, a.kind, a.source_type)
    ds = load_dataset(a.data, extra_feed=added)
    limits = RiskLimits(max_position=a.max_position, max_sector=a.max_sector, min_cash=a.min_cash,
                        min_prob=a.min_prob, max_drawdown=a.max_drawdown)
    result = run_desk(ds, limits)
    if added:
        result["added_feed_items"] = added
    out = Path(a.out)
    written = write_outputs(result, out)
    _print_summary(result, a.top)
    print(f"\nWrote {len(written)} files to {out}/ (desk_result.json, forecasts.md/.csv, portfolio.md/.csv, integrity_log.md, debates/)")
    return 0


def cmd_explain(a) -> int:
    res = json.loads(Path(a.results).read_text(encoding="utf-8"))
    cid = a.company.upper().replace("COMPANY", "").strip()
    comp = res["companies"].get(cid)
    if not comp:
        print(f"error: company {a.company} not found. Known: {', '.join(res['companies'])}", file=sys.stderr)
        return 2
    print(comp["explanation_hi"] if a.lang == "hi" else comp["explanation_en"])
    return 0


def cmd_shock(a) -> int:
    from .compare import compare_runs, shock_report_md
    from .dataset import load_dataset
    from .pipeline import run_desk
    from .shocks import sample_shocks
    ds = load_dataset(a.data)
    before = run_desk(ds)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.scenario == "custom":
        added = _load_added(a.add_feed, a.add_text, a.company, a.kind, a.source_type)
        if not added:
            print("error: --scenario custom needs --add-feed FILE or --add-text TEXT", file=sys.stderr)
            return 2
        scenarios = [{"id": "custom", "title": "Judge-added feed item", "item": it, "expect": ""} for it in added]
    else:
        scenarios = [s for s in sample_shocks(ds.cutoff) if a.scenario in ("all", s["id"])]
    parts = ["# Market Shock rehearsal", ""]
    if ds.synthetic:
        parts += [f"> **SYNTHETIC EXAMPLE DATA.** {ds.label}.", ""]
    for s in scenarios:
        ds2 = load_dataset(a.data, extra_feed=[s["item"]])
        after = run_desk(ds2)
        cmp = compare_runs(before, after)
        md = shock_report_md(s["title"], s["item"], cmp, s.get("expect", ""))
        parts.append(md)
        (out / f"shock_{s['id']}.json").write_text(json.dumps({"scenario": s, "comparison": cmp}, indent=1, ensure_ascii=False), encoding="utf-8")
    report = out / "market_shock.md"
    report.write_text("\n".join(parts), encoding="utf-8")
    print(report.read_text(encoding="utf-8"))
    return 0


def cmd_score(a) -> int:
    from .dataset import load_dataset
    from .scoring import score_all
    result = json.loads(Path(a.results).read_text(encoding="utf-8"))
    ds = load_dataset(a.data) if a.data else None
    docs = ds.documents if ds else []
    start_prices = {cid: s[-1][1] for cid, s in ds.prices.items()} if ds else None
    start_index = ds.index[-1][1] if ds and ds.index else None
    planted = None
    if a.planted:
        planted = json.loads(Path(a.planted).read_text(encoding="utf-8"))
    elif ds and ds.manifest.get("planted"):
        pl = ds.manifest["planted"]
        planted = {}
        for d in ds.documents:
            for key, cid in pl.items():
                if d.company_id == cid and d.doc_id.upper().startswith(("RUMOUR", "HYPE", "FRAUDCLAIM", "POISON")):
                    planted[d.doc_id] = {"should_reject": True}
    scores = score_all(result, a.outcomes, docs, a.sealed, start_prices, start_index, planted)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scores.json").write_text(json.dumps(scores, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(scores, indent=1))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="desk", description="signaldesk: a cited, manipulation-resistant multi-agent research desk.")
    p.add_argument("--version", action="version", version=f"signaldesk {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sample", help="generate the synthetic example dataset")
    s.add_argument("--out", default=str(DEFAULT_SAMPLE))
    s.add_argument("--seed", type=int, default=20261209)
    s.set_defaults(func=cmd_sample)

    s = sub.add_parser("ingest", help="copy/normalise a dataset folder or .zip into the working data folder")
    s.add_argument("path")
    s.add_argument("--out", default="data/official")
    s.add_argument("--cutoff", help="override cutoff date T (YYYY-MM-DD)")
    s.add_argument("--synthetic", action="store_true", help="label the dataset as synthetic")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_ingest)

    s = sub.add_parser("run", help="run the desk: research, debate, forecasts, paper portfolio, explanations")
    s.add_argument("--data", default=str(DEFAULT_SAMPLE))
    s.add_argument("--out", default="outputs")
    s.add_argument("--add-feed", action="append", help="JSON file with a feed item (or list) to add before running")
    s.add_argument("--add-text", action="append", help="text of a feed item to add before running")
    s.add_argument("--company", help="company code for --add-text (e.g. A17); omit for market-wide")
    s.add_argument("--kind", choices=["news", "social", "macro", "filing", "transcript"], help="kind for --add-text")
    s.add_argument("--source-type", help="source type for --add-text (exchange, regulator, news, social, blog)")
    s.add_argument("--top", type=int, default=10)
    s.add_argument("--max-position", type=float, default=0.10)
    s.add_argument("--max-sector", type=float, default=0.25)
    s.add_argument("--min-cash", type=float, default=0.10)
    s.add_argument("--min-prob", type=float, default=0.55)
    s.add_argument("--max-drawdown", type=float, default=0.15)
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("explain", help="plain-language explanation for one company (English or Hindi)")
    s.add_argument("company")
    s.add_argument("--results", default="outputs/sample/desk_result.json")
    s.add_argument("--lang", choices=["en", "hi"], default="en")
    s.set_defaults(func=cmd_explain)

    s = sub.add_parser("shock", help="Market Shock rehearsal: add an item and compare before/after")
    s.add_argument("--data", default=str(DEFAULT_SAMPLE))
    s.add_argument("--scenario", default="all",
                   choices=["all", "real_rate_hike", "fake_fraud_claim", "poisoned_document", "custom"])
    s.add_argument("--add-feed", action="append")
    s.add_argument("--add-text", action="append")
    s.add_argument("--company")
    s.add_argument("--kind")
    s.add_argument("--source-type")
    s.add_argument("--out", default="outputs/shocks")
    s.set_defaults(func=cmd_shock)

    s = sub.add_parser("score", help="score a desk result against sealed outcomes")
    s.add_argument("--results", default="outputs/sample/desk_result.json")
    s.add_argument("--outcomes", help="sealed outcomes CSV/JSON or folder")
    s.add_argument("--sealed", help="folder with future_prices.csv and future_index.csv")
    s.add_argument("--data", default=str(DEFAULT_SAMPLE), help="dataset used for the run (for citation checks)")
    s.add_argument("--planted", help="JSON mapping doc_id -> {should_reject: bool}")
    s.add_argument("--out", default="outputs/scores")
    s.set_defaults(func=cmd_score)
    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
