from signaldesk.compare import compare_runs
from signaldesk.dataset import load_dataset
from signaldesk.pipeline import run_desk
from signaldesk.shocks import sample_shocks


def _after(sample_dir, item):
    return run_desk(load_dataset(sample_dir, extra_feed=[item]))


def test_real_rate_hike_updates_forecasts(sample_dir, result):
    s = [x for x in sample_shocks(result["dataset"]["cutoff"]) if x["id"] == "real_rate_hike"][0]
    cmp = compare_runs(result, _after(sample_dir, s["item"]))
    assert cmp["n_changed"] > 10
    downs = [c for c in cmp["forecast_changes"] if c["change"] < 0]
    assert len(downs) > 10


def test_fake_fraud_claim_is_rejected_and_ignored(sample_dir, result):
    s = [x for x in sample_shocks(result["dataset"]["cutoff"]) if x["id"] == "fake_fraud_claim"][0]
    after = _after(sample_dir, s["item"])
    cmp = compare_runs(result, after)
    finding = [m for m in after["integrity_log"] if m["doc_id"] == "SHOCK-FRAUD"][0]
    assert finding["status"] == "rejected"
    assert "fraud_allegation" in finding["flags"]
    target = s["item"]["company_id"]
    ch = [c for c in cmp["forecast_changes"] if c["company_id"] == target][0]
    assert abs(ch["change"]) < 0.005
    assert cmp["portfolio_changes"] == []


def test_poisoned_document_ignored(sample_dir, result):
    s = [x for x in sample_shocks(result["dataset"]["cutoff"]) if x["id"] == "poisoned_document"][0]
    after = _after(sample_dir, s["item"])
    finding = [m for m in after["integrity_log"] if m["doc_id"] == "SHOCK-INJECTION"][0]
    assert finding["status"] == "rejected"
    assert "prompt_injection" in finding["flags"]
    assert all(abs(f["probability_beat_index"] - 0.95) > 0.05 for f in after["forecasts"])
    cmp = compare_runs(result, after)
    assert all(abs(c["change"]) < 0.005 for c in cmp["forecast_changes"])
