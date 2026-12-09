import csv
import json
import zipfile

from signaldesk.dataset import load_dataset, resolve_columns
from signaldesk.synthetic import generate


def test_sample_loads(ds):
    assert len(ds.companies) == 48
    assert ds.synthetic is True
    assert "SYNTHETIC" in ds.label
    kinds = {d.kind for d in ds.documents}
    assert {"results", "transcript", "macro", "news", "social"} <= kinds


def test_generation_is_deterministic(tmp_path):
    generate(tmp_path / "a", seed=7)
    generate(tmp_path / "b", seed=7)
    assert (tmp_path / "a" / "prices.csv").read_text(encoding="utf-8") == (tmp_path / "b" / "prices.csv").read_text(encoding="utf-8")
    assert (tmp_path / "a" / "feed" / "feed.csv").read_text(encoding="utf-8") == (tmp_path / "b" / "feed" / "feed.csv").read_text(encoding="utf-8")


def test_cutoff_blocks_future_prices(sample_dir):
    ds = load_dataset(sample_dir)
    cutoff = json.loads((sample_dir / "manifest.json").read_text(encoding="utf-8"))["cutoff"]
    assert max(d for s in ds.prices.values() for d, _, _ in s) <= cutoff
    assert not hasattr(ds, "outcomes"), "the loader must not read sealed outcomes"


def test_column_aliases():
    cols = resolve_columns(["Date", "Ticker", "Adj Close", "Vol"])
    assert cols["company_id"] == "Ticker"
    assert cols["close"] == "Adj Close"
    assert cols["date"] == "Date"


def test_zip_and_wide_prices(tmp_path):
    root = tmp_path / "wide"
    root.mkdir()
    with (root / "prices.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "Company A17", "B02"])
        for i in range(5):
            w.writerow([f"2031-01-0{i+1}", 100 + i, 50 + i])
    with (root / "companies.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "sector"])
        w.writerow(["A17", "Auto"])
        w.writerow(["B02", "Banking"])
    (root / "news").mkdir()
    (root / "news" / "n1.txt").write_text("---\ndate: 2031-01-03\nsource_type: news\n---\nCompany A17 opens new plant.\n")
    z = tmp_path / "wide.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for p in root.rglob("*"):
            if p.is_file():
                zf.write(p, p.relative_to(root))
    ds = load_dataset(z)
    assert set(ds.prices) == {"A17", "B02"}
    assert ds.companies["A17"].sector == "Auto"
    assert ds.index, "equal-weight index should be derived when no index file exists"
    assert any(d.company_id == "A17" and d.kind == "news" for d in ds.documents)


def test_judge_added_item(sample_dir):
    ds = load_dataset(sample_dir, extra_feed=[{"text": "Company A17 wins order", "company_id": "Company A17", "kind": "social"}])
    added = [d for d in ds.documents if d.origin == "judge_added"]
    assert len(added) == 1
    assert added[0].company_id == "A17"
    assert added[0].date == ds.cutoff
