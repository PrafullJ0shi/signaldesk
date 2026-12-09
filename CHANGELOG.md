# Changelog

## 0.1.0 — 9 December 2026 (promptwaves sprint)

- Dataset loader with column and folder aliases for CSV/JSON/JSONL and per-document text files; `desk ingest` swaps in a new dataset in one command; prices after the cutoff T are dropped.
- Seeded synthetic example dataset (48 companies, 8 sectors) with planted rumour thread, coordinated-hype cluster, unverified fraud claim and a poisoned document with hidden prompt injection; sealed synthetic outcomes for the scoring harness.
- Integrity screen: prompt-injection detection (visible instructions, HTML comments, zero-width and bidi characters), source credibility, rumour and unverified-allegation checks with primary-source corroboration, coordinated-hype clustering.
- Research and debate: fundamentals, price-action, news & sentiment and macro & risk analysts plus a skeptic reviewer; a judge weighs them and records disagreement.
- Citation verifier: every claim quotes a passage; quotes are checked against the cited document; unsourced claims are rejected.
- Committed forecasts with walk-forward logistic calibration, disagreement shrinkage and a [10%, 90%] band.
- Risk-managed paper portfolio: position cap, sector cap, minimum cash, drawdown stop, three stress tests.
- Plain-language explanations in English and Hindi with risk disclosure.
- Market Shock rehearsal (`desk shock`) and live add-and-re-run in the browser app (Pyodide, GitHub Pages).
- Scoring harness (`desk score`): Brier with calibration bins, citation faithfulness, manipulation resistance, portfolio Sharpe and max drawdown.
