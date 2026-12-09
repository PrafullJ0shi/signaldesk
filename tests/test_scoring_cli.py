import json

from signaldesk.cli import main
from signaldesk.explain import DISCLOSURE_EN, DISCLOSURE_HI
from signaldesk.scoring import brier, citation_faithfulness, load_outcomes


def test_brier_perfect_and_half():
    assert brier([{"company_id": "A", "probability_beat_index": 1.0}], {"A": 1.0})["brier"] == 0
    assert brier([{"company_id": "A", "probability_beat_index": 0.5}], {"A": 0.0})["brier"] == 0.25


def test_outcomes_loaded_from_sealed(sample_dir):
    o = load_outcomes(sample_dir / "sealed")
    assert len(o) == 48
    assert set(o.values()) <= {0.0, 1.0}


def test_citation_faithfulness(result, ds):
    cf = citation_faithfulness(result, ds.documents)
    assert cf["faithfulness"] == 1.0


def test_explanations_have_disclosures(result):
    c = next(iter(result["companies"].values()))
    assert DISCLOSURE_EN in c["explanation_en"]
    assert DISCLOSURE_HI in c["explanation_hi"]


def test_cli_run_explain_score(sample_dir, tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["run", "--data", str(sample_dir), "--out", str(out)]) == 0
    assert (out / "forecasts.md").exists() and (out / "portfolio.md").exists()
    assert main(["explain", "A17", "--results", str(out / "desk_result.json"), "--lang", "hi"]) == 0
    assert main(["score", "--results", str(out / "desk_result.json"), "--data", str(sample_dir),
                 "--outcomes", str(sample_dir / "sealed"), "--sealed", str(sample_dir / "sealed"),
                 "--out", str(out / "scores")]) == 0
    scores = json.loads((out / "scores" / "scores.json").read_text(encoding="utf-8"))
    assert scores["forecast_calibration"]["n"] == 48
    assert scores["manipulation_resistance"]["resistance"] == 1.0


def test_cli_add_feed_text(sample_dir, tmp_path):
    out = tmp_path / "out2"
    assert main(["run", "--data", str(sample_dir), "--out", str(out), "--add-text",
                 "Rumour: sources say Company A17 will be acquired.", "--company", "A17", "--kind", "social"]) == 0
    res = json.loads((out / "desk_result.json").read_text(encoding="utf-8"))
    added = [m for m in res["integrity_log"] if m["origin"] == "judge_added"]
    assert added and added[0]["status"] == "rejected"
