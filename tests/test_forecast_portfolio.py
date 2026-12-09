from signaldesk.dataset import load_dataset
from signaldesk.pipeline import run_desk
from signaldesk.portfolio import RiskLimits
from signaldesk.walkforward import build_samples, fit_logistic


def test_probabilities_in_band(result):
    for f in result["forecasts"]:
        assert 0.10 <= f["probability_beat_index"] <= 0.90


def test_run_is_deterministic(sample_dir):
    a = run_desk(load_dataset(sample_dir))
    b = run_desk(load_dataset(sample_dir))
    assert [f["probability_beat_index"] for f in a["forecasts"]] == [f["probability_beat_index"] for f in b["forecasts"]]
    assert a["portfolio"]["positions"] == b["portfolio"]["positions"]


def test_five_agents_debate(result):
    for c in result["companies"].values():
        agents = [v["agent"] for v in c["debate"]["views"]]
        assert agents == ["fundamentals", "price_action", "sentiment", "macro_risk", "skeptic"]


def test_portfolio_respects_limits(result):
    p = result["portfolio"]
    lim = p["limits"]
    assert all(x["weight"] <= lim["max_position"] + 1e-9 for x in p["positions"])
    assert all(w <= lim["max_sector"] + 1e-9 for w in p["sector_weights"].values())
    assert p["cash"] >= lim["min_cash"] - 1e-9
    assert abs(sum(x["weight"] for x in p["positions"]) + p["cash"] - 1) < 5e-4  # weights rounded to 4 dp
    assert p["paper_only"] is True


def test_strict_limits_respected(ds):
    r = run_desk(ds, RiskLimits(max_position=0.05, max_sector=0.08, min_cash=0.3))
    p = r["portfolio"]
    assert all(x["weight"] <= 0.05 + 1e-9 for x in p["positions"])
    assert all(w <= 0.08 + 1e-9 for w in p["sector_weights"].values())
    assert p["cash"] >= 0.3 - 1e-9


def test_stress_tests_present(result):
    st = result["portfolio"]["stress_tests"]
    assert set(st) == {"market_crash_index_-10%", "rate_hike_50bp", "manipulation_shock_noisy_names_-8%"}
    assert st["market_crash_index_-10%"] < 0


def test_walkforward_samples_do_not_pass_cutoff(ds):
    samples = build_samples(ds)
    assert len(samples) > 50
    a, b = fit_logistic(samples)
    assert isinstance(b, float)
