#!/usr/bin/env bash
# The overnight pass: every config once, then a second run of the three main configs.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$HERE/../runs/20261113-memprov.jsonl}"
"$HERE/suite.py" -c baseline,mem0,supermemory,supermemory-catalog,mem0-only,supermemory-only -n 1 --cap 2400 --out "$OUT"
"$HERE/suite.py" -c baseline,mem0,supermemory -n 1 --first-run 2 --cap 2400 --out "$OUT"
echo "NIGHT DONE"
