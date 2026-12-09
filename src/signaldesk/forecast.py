"""Committed forecasts: probability that a company beats the index over the horizon.

p = sigmoid(a + b * evidence), then shrunk towards 50%:
  * by analyst disagreement (spread-out views mean less certainty),
  * by a fixed conservatism factor,
  * to a hard band [0.10, 0.90] so the desk never states near-certainty.
The mapping (a, b) comes from walk-forward calibration on the visible history.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .agents import Debate
from .walkforward import Calibration

P_MIN, P_MAX = 0.10, 0.90
CONSERVATISM = 0.85


@dataclass
class Forecast:
    company_id: str
    name: str
    sector: str
    probability: float
    raw_probability: float
    direction: str
    statement: str
    evidence_score: float
    disagreement: float
    horizon_weeks: int = 4
    supporting_claims: list[str] = field(default_factory=list)
    opposing_claims: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "company_id": self.company_id, "name": self.name, "sector": self.sector,
            "probability_beat_index": round(self.probability, 4),
            "raw_probability": round(self.raw_probability, 4),
            "direction": self.direction, "statement": self.statement,
            "evidence_score": round(self.evidence_score, 4), "disagreement": round(self.disagreement, 4),
            "horizon_weeks": self.horizon_weeks,
            "supporting_claims": self.supporting_claims, "opposing_claims": self.opposing_claims,
        }


def commit(debate: Debate, cal: Calibration, name: str, sector: str, horizon_weeks: int = 4) -> Forecast:
    raw = cal.prob(debate.evidence_score)
    shrink = CONSERVATISM / (1.0 + 1.5 * debate.disagreement)
    p = 0.5 + (raw - 0.5) * shrink
    p = max(P_MIN, min(P_MAX, p))
    verified = [c for c in debate.claims if c.status == "verified"]
    side = 1 if p >= 0.5 else -1
    supporting = [c.claim_id for c in verified if c.polarity * side > 0]
    opposing = [c.claim_id for c in verified if c.polarity * side < 0]
    pct = p * 100
    if p >= 0.5:
        direction = "beat"
        statement = f"{pct:.1f}% chance that {name} beats the index over the next {horizon_weeks} weeks"
    else:
        direction = "lag"
        statement = f"{100 - pct:.1f}% chance that {name} lags the index over the next {horizon_weeks} weeks"
    return Forecast(debate.company_id, name, sector, p, raw, direction, statement, debate.evidence_score,
                    debate.disagreement, horizon_weeks, supporting, opposing)
