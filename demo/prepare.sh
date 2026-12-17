#!/usr/bin/env sh
# Create a writable copy of the checked-in corpus for the demo (default: var/demo-data).
# The demo imports the FY2023 report into this copy, never into data/tenants.
set -eu
cd "$(dirname "$0")/.."
OUT="${1:-var/demo-data}"
rm -rf "$OUT"
mkdir -p "$OUT"
cp -R data/tenants/. "$OUT/"
chmod -R a+rX "$OUT"
echo "Demo corpus ready in $OUT (FY2024-FY2025 Northstar reports; FY2023 not yet imported)."
