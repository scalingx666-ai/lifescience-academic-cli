#!/usr/bin/env bash
# End-to-end live smoke test. Requires network. Usage: bash scripts/smoke.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
paper() { PYTHONPATH="$ROOT/src" python3 -m paper_cli "$@"; }

check() {
  python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("ok") is True, d; print("ok:", d.get("meta",{}).get("command","?"), "count=", d.get("meta",{}).get("count"))'
}

echo "== health =="
paper health | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"]; print({k:d["meta"][k] for k in ("ok","degraded","down","skipped")})'

echo "== search (fast) =="
paper search "CRISPR base editing" --source fast --limit 2 | check

echo "== get =="
paper get PMID:26017442 | check

echo "== fulltext outline =="
paper fulltext PMC8371605 --outline | check

echo "== fulltext section =="
paper fulltext PMC8371605 --section abstract --max-chars 500 | check

echo "== citations =="
paper citations PMID:26017442 --limit 2 --no-resolve | check

echo "== export =="
paper export PMID:26017442 --style bibtex | check

echo "== trial =="
paper trial search melanoma --limit 1 | check

echo "== mesh =="
paper mesh "diabetes mellitus" --limit 1 | check

echo "ALL SMOKE CHECKS PASSED"
