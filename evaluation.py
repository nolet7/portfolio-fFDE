import json
from statistics import median
from time import perf_counter
from app.engine import answer, retrieve
from app.main import REPORTS

CASES = [
    ("Why did revenue grow from FY2024 to FY2025?", "25.00%", {8, 18, 20}),
    ("What was FY2025 operating margin?", "12.00%", {20, 21}),
    ("FY2024 revenue", "USD 120 million", {18}),
    ("Forecast FY2026 revenue", None, set()),
    ("What was FY2023 revenue?", None, set()),
    ("What was FY2025 revenue in Europe?", None, set()),
]


def run():
    rows = json.loads(REPORTS.read_text())
    answer_hits = refusal_hits = retrieved = citation_hits = 0
    durations = []
    for question, expected, pages in CASES:
        started = perf_counter()
        result = answer(question, rows, "northstar")
        durations.append((perf_counter() - started) * 1000)
        if expected is None:
            refusal_hits += result["status"] == "refused" and not result["sources"]
            continue
        retrieved += len(pages & {row["page"] for row in retrieve(question, rows, "northstar")})
        answer_hits += expected in result["answer"]
        citation_hits += pages == {row["page"] for row in result["sources"]}
    expected_sources = sum(len(pages) for _, _, pages in CASES)
    print(json.dumps({"recall_at_5": retrieved / expected_sources, "answer_fact_matches": answer_hits,
                      "exact_citation_matches": citation_hits, "correct_refusals": refusal_hits,
                      "median_engine_ms": round(median(durations), 3)}, indent=2))
    assert retrieved == expected_sources and answer_hits == citation_hits == refusal_hits == 3


if __name__ == "__main__":
    run()
