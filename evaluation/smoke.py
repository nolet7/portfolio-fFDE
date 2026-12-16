"""Exercise real HTTP adapters and a committed-but-timed-out sandbox payment."""
import argparse
import os
import time

import httpx


def wait_until(check, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            result = check()
            if result:
                return result
        except httpx.RequestError:
            pass
        time.sleep(0.5)
    raise RuntimeError("Condition timed out")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--sandbox", action="store_true", help="Use only on a fresh synthetic sandbox")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url) as client:
        wait_until(lambda: client.get("/health").is_success)
        assert client.get("/ops").status_code == 401
        handler = {"Authorization": f"Bearer {os.environ['DEMO_HANDLER_TOKEN']}"}
        claim = client.post("/claims/CLM-1002/assess", headers=handler).raise_for_status().json()
        exception = client.post("/claims/CLM-1003/assess", headers=handler).raise_for_status().json()
        assert exception["state"] == "referred"
        assert claim["result"]["cents"] == 12500
        if args.sandbox:
            approver = {"Authorization": f"Bearer {os.environ['DEMO_APPROVER_TOKEN']}"}
            client.post("/claims/CLM-1002/approve", json={"revision": claim["revision"]},
                        headers=approver).raise_for_status()

            def payment_complete():
                result = client.get("/claims/CLM-1002", headers=handler).raise_for_status().json()
                return result if result["state"] == "paid" else None

            paid = wait_until(payment_complete)
            print("Payment completed. Audit events:", [entry["event"] for entry in paid["audit"]])
        print("Verified readiness, authorization, policy calculation and evidence referral.")


if __name__ == "__main__":
    main()
