# Architecture

```
dataset folder ──> loader/adapter ──> integrity screen ──> research ──> debate ──> citation verifier
                                          │                                            │
                                          │ rejected items logged                      v
                                          └──────────────────────────────>  committed forecasts (calibrated)
                                                                                       │
                                                     plain-language explanation <── judge thesis
                                                        (English, Hindi)              │
                                                                                      v
                                                                      risk-managed paper portfolio + stress tests
```

## Stages

1. **Loader** (`dataset.py`). Reads folders or zips, maps column aliases, normalises company codes
   and dates, drops prices after the cutoff T.
2. **Integrity screen** (`integrity.py`). Treats all document text as data.
   - Prompt injection: instruction-like phrases (override of prior instructions, role/mode switch,
     attempts to steer a rating or suppress citations, chat-template markers), hidden HTML comments,
     zero-width and bidi control characters. Hidden segments and instruction sentences are removed
     from the working copy; documents with steering injections are excluded from evidence.
   - Source credibility: exchange, regulator and company documents are primary; news outlets are
     mid; social and blogs are low; new accounts are down-weighted.
   - Rumours and unverified fraud allegations are rejected unless a primary source corroborates the
     same event.
   - Coordinated hype: near-duplicate posts (word-trigram Jaccard >= 0.55) about one company from
     at least three accounts within two days, with new accounts (median age <= 30 days) or four or
     more posts.
3. **Research** (`features.py`, `retrieval.py`). Price statistics (20/60-day excess return vs the
   index, volatility, beta, volume ratio, drawdown) are written into a derived document
   `PRICE-<id>` so price claims can cite a sentence. Revenue growth, profit growth, margin change,
   guidance and demand tone are extracted from filings and transcripts with the sentence they came
   from. BM25 over sentence passages supports retrieval.
4. **Debate** (`agents.py`). Four analysts and a skeptic:
   - Fundamentals analyst (filings, results, calls)
   - Price-action analyst (momentum, volume)
   - News & sentiment analyst (only feed items that passed the screen, weighted by credibility)
   - Macro & risk analyst (policy-rate stance, sector sensitivity, volatility, drawdown)
   - Skeptic reviewer (reports what was rejected; carries no direction)
   The judge weighs stances by role weight and confidence, and measures disagreement.
5. **Citation verifier** (`citations.py`). Each claim carries citations (document id, passage id,
   quoted span). A citation is verified only if the document exists and the quote occurs in it
   after whitespace/Unicode normalisation, and the document was not excluded by the integrity
   screen. Unsourced claims are rejected and never appear in supporting lists or explanations.
6. **Forecast** (`forecast.py`, `walkforward.py`). Probability that the company beats the index over
   four weeks: logistic mapping of the judge's evidence score, fitted by walk-forward on the visible
   price history, then shrunk toward 50% for disagreement and conservatism, and clipped to
   [10%, 90%].
7. **Paper portfolio** (`portfolio.py`). Candidates need P >= 55% and at least one verified
   supporting claim. Weights are proportional to edge / volatility, with a position cap (10%),
   sector cap (25%), minimum cash (10%) and a drawdown stop (15% on the visible history). Stress
   tests: index -10% (beta-adjusted), rate hike of 50 bp by sector, and an -8% gap in names with
   rejected feed items.
8. **Explanation** (`explain.py`). Template-based plain language in English and Hindi, with the
   risk disclosure.
9. **Outputs** (`report.py`) and **scoring** (`scoring.py`): Brier score with calibration bins,
   citation faithfulness, manipulation resistance on planted items, portfolio Sharpe and max
   drawdown over the sealed window.

## Live re-run

`desk run --add-text ...` / `desk shock` and the web app add a feed item and run the whole pipeline
again. `compare.py` reports which forecasts and portfolio weights changed and how the screen
treated the new item.

## Models and cost

The default desk uses no hosted model: rule-based and statistical agents, BM25 retrieval and a
logistic calibration. A full run on the 48-company sample takes well under a second on a laptop
CPU and in the browser (Pyodide). An optional LLM rewrite of the explanation is available through
`SIGNALDESK_LLM_BASE_URL`, `SIGNALDESK_LLM_API_KEY` and `SIGNALDESK_LLM_MODEL` (any
OpenAI-compatible endpoint); it is off unless set, and a rewrite that introduces numbers not in
the verified note is discarded.
