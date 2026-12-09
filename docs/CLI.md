# CLI reference

| Command | What it does |
|---|---|
| `desk sample [--out data/sample] [--seed N]` | generate the synthetic example dataset |
| `desk ingest PATH [--out data/official] [--cutoff YYYY-MM-DD] [--force]` | copy/normalise a dataset folder or zip and print what was found |
| `desk run [--data DIR] [--out DIR] [--add-feed FILE.json] [--add-text TEXT --company A17 --kind social]` | run the desk and write forecasts, portfolio, debates, integrity log |
| `desk explain COMPANY [--lang en\|hi] [--results FILE]` | plain-language explanation for one company |
| `desk shock [--scenario all\|real_rate_hike\|fake_fraud_claim\|poisoned_document\|custom] [--add-text TEXT ...]` | Market Shock rehearsal with before/after comparison |
| `desk score [--results FILE] [--outcomes FILE] [--sealed DIR] [--data DIR]` | Brier, citation faithfulness, manipulation resistance, portfolio Sharpe and drawdown |

Risk limits for `desk run`: `--max-position 0.10 --max-sector 0.25 --min-cash 0.10 --min-prob 0.55 --max-drawdown 0.15`.

## Judge-added feed item (JSON)

```json
{
  "doc_id": "JUDGE-1",
  "kind": "social",
  "company_id": "A17",
  "source_type": "social",
  "author_age_days": 4,
  "text": "Rumour: sources say Company A17 ..."
}
```

Only `text` is required. `kind` is one of news, social, macro, filing, transcript. Use
`company_id: "MARKET"` for market-wide items such as a central-bank decision.
