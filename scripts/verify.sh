#!/bin/bash
# Run every check that works without installing anything.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
python3 -B -I tests/static.py
echo "SKIP browser layout: test_site.py needs Playwright and /usr/bin/chromium"
echo "PASS static checks"
