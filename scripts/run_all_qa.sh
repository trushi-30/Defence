#!/usr/bin/env bash
#
# run_all_qa.sh - one command to test the whole platform.
#
# Runs every tier (suite, engines, end-to-end MCP wire, REST API) using the
# project venv directly, so it works whether or not the venv is activated and
# never depends on `python` being on PATH. Prints one green/red summary.
#
# Usage:   bash scripts/run_all_qa.sh
#
# No em dashes, civilian only, like the rest of the repo.

set -uo pipefail

# repo root is the parent of this script's directory, regardless of where it is called from
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "FATAL: venv python not found at $PY"
  exit 1
fi

# isolate any audit-log writes from the real store
export DTI_STORE_DIR="${DTI_STORE_DIR:-/tmp/dti_qa}"

PASS=0
FAIL=0
declare -a RESULTS

run() {  # run "label" command...
  local label="$1"; shift
  echo ""
  echo "============================================================"
  echo ">>> $label"
  echo "============================================================"
  if "$@"; then
    RESULTS+=("PASS  $label")
    PASS=$((PASS+1))
  else
    RESULTS+=("FAIL  $label")
    FAIL=$((FAIL+1))
  fi
}

# Tier 0: pins intact (the rotor engine breaks if numpy/scipy moved)
run "pins intact (numpy 2.2.6 / scipy 1.15.3)" \
  "$PY" -c "import numpy,scipy,sys; ok = numpy.__version__=='2.2.6' and scipy.__version__=='1.15.3'; print('numpy',numpy.__version__,'scipy',scipy.__version__); sys.exit(0 if ok else 1)"

# Tier 1: the full test suite (the ground truth)
run "full pytest suite" \
  "$PY" -m pytest -q

# Tier 2: each engine's own self-test runs without error
for mod in multibody contact conformal robustness calibrate; do
  run "engine self-test: $mod" "$PY" "src/$mod.py"
done

# Tier 3: end-to-end agent workflow over the real MCP stdio wire
run "end-to-end MCP wire QA (21 checks)" \
  "$PY" "$ROOT/scripts/qa_e2e.py"

# Tier 4: REST API answers a live HTTP request
rest_check() {
  "$PY" src/rest_api.py >/tmp/dti_rest_qa.log 2>&1 &
  local pid=$!
  # give uvicorn a moment to bind
  local ok=1
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    sleep 1
    if curl -s -f http://127.0.0.1:8000/health >/tmp/dti_rest_health.txt 2>/dev/null; then
      ok=0; break
    fi
  done
  kill "$pid" >/dev/null 2>&1
  wait "$pid" 2>/dev/null
  if [ "$ok" -eq 0 ]; then
    echo "health: $(cat /tmp/dti_rest_health.txt)"
    return 0
  fi
  echo "REST server did not answer /health; see /tmp/dti_rest_qa.log"
  return 1
}
run "REST API live /health" rest_check

# --- summary -----------------------------------------------------------------
echo ""
echo "############################################################"
echo "# QA SUMMARY"
echo "############################################################"
for r in "${RESULTS[@]}"; do
  echo "  $r"
done
echo "------------------------------------------------------------"
echo "  $PASS passed, $FAIL failed"
echo "############################################################"

exit $(( FAIL > 0 ? 1 : 0 ))
