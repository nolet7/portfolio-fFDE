"""Scripted demo of the analyzer against a running instance (standard library only).

    python3 demo/walkthrough.py                       # uses .env tokens, http://127.0.0.1:8000
    python3 demo/walkthrough.py --base-url https://analyzer.example.com

Each step prints the question, the status, the answer and its citations, then
checks the answer against what the demo expects. The script detects whether the
FY2023 report has been imported and adjusts the ingestion act accordingly.
Exit code is non-zero if any check fails, so it doubles as a deployment smoke test.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BOLD, DIM, GREEN, RED, RESET = (
    ("\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[0m") if sys.stdout.isatty() else ("",) * 5
)


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"').strip("'")
    values.update({k: v for k, v in os.environ.items() if k.startswith("DEMO_")})
    return values


class Client:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def call(self, method: str, path: str, token: str | None, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{self.base_url}{path}", data=data, method=method)  # noqa: S310
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")


class Demo:
    def __init__(self, client: Client) -> None:
        self.client = client
        self.failures = 0

    def act(self, title: str, note: str) -> None:
        print(f"\n{BOLD}== {title} =={RESET}\n{DIM}{note}{RESET}")

    def ask(
        self,
        role: str,
        token: str,
        question: str,
        status: str,
        contains: tuple[str, ...] = (),
        *,
        absent: tuple[str, ...] = (),
    ) -> None:
        code, body = self.client.call("POST", "/v1/ask", token, {"question": question})
        print(f"\n{BOLD}[{role}] {question}{RESET}")
        if code != 200:
            print(f"  {RED}HTTP {code}: {body}{RESET}")
            self.failures += 1
            return
        reason = f" ({body['reason']})" if body.get("reason") else ""
        print(f"  status: {body['status']}{reason}")
        print(textwrap.indent(textwrap.fill(body["answer"], 96), "  "))
        for source in body["sources"]:
            print(
                f"  {DIM}- {source['source']} rev {source['revision']}, PDF p.{source['page']}: {source['text']}{RESET}"
            )
        problems = [] if body["status"] == status else [f"expected status {status}"]
        problems += [f"missing '{c}'" for c in contains if c not in body["answer"]]
        problems += [f"should not contain '{a}'" for a in absent if a in body["answer"]]
        if problems:
            self.failures += 1
            print(f"  {RED}CHECK FAILED: {'; '.join(problems)}{RESET}")
        else:
            print(f"  {GREEN}check ok{RESET}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", default=os.environ.get("ANALYZER_URL", "http://127.0.0.1:8000"))
    args = parser.parse_args()
    env = load_env()
    analyst, controller = env.get("DEMO_ANALYST_TOKEN"), env.get("DEMO_CONTROLLER_TOKEN")
    if not analyst or not controller:
        print(
            "Set DEMO_ANALYST_TOKEN and DEMO_CONTROLLER_TOKEN (in .env or the environment). Try: make demo-env",
            file=sys.stderr,
        )
        return 2

    client = Client(args.base_url)
    demo = Demo(client)
    try:
        code, ready = client.call("GET", "/readyz", None)
    except urllib.error.URLError as exc:
        print(
            f"Cannot reach {args.base_url}: {exc.reason}. Is the analyzer running? Try: make demo-up", file=sys.stderr
        )
        return 2
    if code != 200:
        print(f"Analyzer is not ready ({code}): {ready}", file=sys.stderr)
        return 2

    _, docs = client.call("GET", "/v1/documents", analyst)
    imported = any(d["doc_id"] == "ns-ar-fy2023" for d in docs.get("documents", []))

    demo.act("1. Cited answers", "Every figure is computed with Decimal arithmetic from cited, reviewed report facts.")
    demo.ask(
        "analyst",
        analyst,
        "Why did revenue grow from FY2024 to FY2025?",
        "answered",
        ("increased 25.00%", "subscription renewals"),
    )
    demo.ask("analyst", analyst, "What was FY2025 operating margin?", "answered", ("12.00%",))
    demo.ask(
        "analyst", analyst, "How did commercial segment revenue change from FY2024 to FY2025?", "answered", ("28.57%",)
    )

    demo.act(
        "2. Restatements",
        "The FY2025 report restated FY2024 operating income. The latest filing wins, and both are cited.",
    )
    demo.ask(
        "analyst", analyst, "What was FY2024 operating margin?", "answered", ("10.50%", "originally USD 13,200,000")
    )
    demo.ask(
        "analyst",
        analyst,
        "How did operating margin change from FY2024 to FY2025?",
        "answered",
        ("1.50 percentage points",),
    )

    demo.act("3. Guardrails", "Out-of-scope questions are refused with a reason; nothing is guessed.")
    demo.ask("analyst", analyst, "Forecast FY2026 revenue", "refused")
    demo.ask("analyst", analyst, "Should I buy shares based on FY2025 revenue?", "refused")
    demo.ask("analyst", analyst, "What was FY2025 revenue in Europe?", "refused", ("'europe'",))

    demo.act("4. Entitlements", "The draft board pack is restricted to controllers.")
    question = "Why did operating margin expand from FY2024 to FY2025?"
    demo.ask("analyst", analyst, question, "answered", ("pricing discipline",), absent=("bonus accruals",))
    demo.ask("controller", controller, question, "answered", ("pricing discipline", "bonus accruals"))

    if imported:
        demo.act(
            "5. Ingestion (after import)", "The FY2023 report was imported, so FY2023 questions now have cited answers."
        )
        demo.ask("analyst", analyst, "What was FY2023 revenue?", "answered", ("USD 100,000,000",))
        demo.ask("analyst", analyst, "How did revenue change from FY2023 to FY2025?", "answered", ("increased 50.00%",))
        demo.ask("analyst", analyst, "What was FY2023 operating margin?", "answered", ("10.00%",))
        demo.ask(
            "analyst", analyst, "Why did revenue grow in FY2023?", "partial", ("framework contracts", "FY2022 revenue")
        )
    else:
        demo.act(
            "5. Ingestion (before import)",
            "FY2023 is not in the corpus yet. Run `make demo-import`, then re-run this walkthrough.",
        )
        demo.ask("analyst", analyst, "What was FY2023 revenue?", "refused", ("not in the available reports",))
        demo.ask(
            "analyst", analyst, "What was FY2023 and FY2024 revenue?", "partial", ("USD 120,000,000", "Not answered")
        )

    print()
    if demo.failures:
        print(f"{RED}{demo.failures} check(s) failed.{RESET}")
        return 1
    print(f"{GREEN}All demo checks passed.{RESET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
