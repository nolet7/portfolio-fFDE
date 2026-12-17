"""Create .env with fresh random demo tokens (keeps an existing .env untouched)."""

import secrets
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"

if ENV.exists():
    print(".env already exists; leaving it unchanged.")
else:
    ENV.write_text(
        "APP_ENV=dev\n"
        "AUTH_MODE=demo\n"
        f"DEMO_ANALYST_TOKEN={secrets.token_urlsafe(24)}\n"
        f"DEMO_CONTROLLER_TOKEN={secrets.token_urlsafe(24)}\n"
        "CORPUS_DIR=./var/demo-data\n"
    )
    ENV.chmod(0o600)
    print(f"Wrote {ENV} with new demo tokens:")
    print(ENV.read_text())
