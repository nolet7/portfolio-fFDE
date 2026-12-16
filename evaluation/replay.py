"""Replay a small synthetic shadow-mode set and expose the ROI assumptions."""
import json
from time import perf_counter
from app.domain import DATA, Claim, assess

EXPECTED = {
    "CLM-1001": ("review", 8200),
    "CLM-1002": ("review", 12500),
    "CLM-1003": ("referred", 0),
    "CLM-1004": ("ineligible", 0),
}


def run():
    policies = json.loads((DATA / "policies.json").read_text())
    records = json.loads((DATA / "claims.json").read_text())
    started = perf_counter()
    actual = {row["id"]: assess(Claim.model_validate(row), policies)
              for row in records if row["tenant"] == "atlas"}
    elapsed = perf_counter() - started
    exact = sum((actual[key]["state"], actual[key]["cents"]) == expected for key, expected in EXPECTED.items())
    baseline_minutes, assisted_minutes = 12, 5
    annual_cases, hourly_cost = 6000, 45
    hours = annual_cases * (baseline_minutes - assisted_minutes) / 60
    report = {
        "data": "synthetic portfolio simulation",
        "decision_and_amount_agreement": f"{exact}/{len(EXPECTED)}",
        "referral_count": sum(row["state"] == "referred" for row in actual.values()),
        "cases_with_review_package": sum(row["state"] == "review" for row in actual.values()),
        "assumed_minutes_manual": baseline_minutes,
        "assumed_minutes_assisted": assisted_minutes,
        "simulated_cycle_time_reduction_pct": round(100 * (baseline_minutes - assisted_minutes) / baseline_minutes, 1),
        "assumed_annual_cases": annual_cases,
        "assumed_loaded_hourly_cost_usd": hourly_cost,
        "estimated_gross_annual_staff_hours": hours,
        "estimated_gross_annual_capacity_value_usd": hours * hourly_cost,
        "local_rule_replay_ms": round(elapsed * 1000, 3),
    }
    print(json.dumps(report, indent=2))
    if exact != len(EXPECTED):
        raise SystemExit(1)


if __name__ == "__main__":
    run()
