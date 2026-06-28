#!/usr/bin/env bash
#
# fork_and_setup.sh
# Bootstraps the Drone DTI code resources and pulls the auto-fetchable datasets.
# Companion to DRONE_DTI_RESOURCES_MANIFEST.md. Civilian use only.
#
# HARDENED over the original draft to protect this project's two non-negotiables:
#   1. The pinned numeric stack (numpy 2.2.6 / scipy 1.15.3 / wisdem 4.0.5). The
#      CCBlade rotor engine breaks on any other numpy/scipy. So the pin-RISKY
#      heavy packages (pymc, botorch, gpytorch, drake, torch) are OFF by default
#      and gated behind HEAVY=1, and the script VERIFIES wisdem still imports
#      after every install phase, aborting if a pin was disturbed.
#   2. License guardrails: permissive deps are pip-installed (embed); GPL/AGPL
#      tools are cloned into external/ as separate processes only, never imported.
#
# Usage:
#   bash scripts/fork_and_setup.sh                 # safe: precision layer + pin-safe engines + UIUC data
#   HEAVY=1 bash scripts/fork_and_setup.sh         # also install pin-risky heavy ML deps (own venv recommended)
#   CLONE_REPOS=1 bash scripts/fork_and_setup.sh   # also clone the (large) source + GPL repos
#   FORK=1 GH_ORG=youorg CLONE_REPOS=1 bash scripts/fork_and_setup.sh   # fork instead of clone
#
set -euo pipefail

FORK="${FORK:-0}"
GH_ORG="${GH_ORG:-}"
HEAVY="${HEAVY:-0}"               # 1 = also install pin-risky heavy ML deps
CLONE_REPOS="${CLONE_REPOS:-0}"  # 1 = also clone the large source + GPL repos
ROOT="${ROOT:-$(pwd)/drone_dti_resources}"
EMBED_DIR="$ROOT/embed"
EXTERNAL_DIR="$ROOT/external"
DATA_DIR="${DATA_DIR:-$(pwd)/data}"
PY="${PY:-.venv/bin/python}"
command -v "$PY" >/dev/null 2>&1 || PY="python3"

mkdir -p "$EMBED_DIR" "$EXTERNAL_DIR" "$DATA_DIR"
echo "Root: $ROOT   Python: $PY   Heavy: $HEAVY   Clone repos: $CLONE_REPOS"

verify_pins () {
  echo ">> verifying the pinned numeric stack still imports"
  "$PY" - <<'PYEOF'
import sys
import numpy, scipy
assert numpy.__version__ == "2.2.6", f"numpy moved to {numpy.__version__}; CCBlade needs 2.2.6"
assert scipy.__version__ == "1.15.3", f"scipy moved to {scipy.__version__}; CCBlade needs 1.15.3"
from wisdem.ccblade.ccblade import CCBlade  # noqa: F401
print("   OK: numpy 2.2.6, scipy 1.15.3, wisdem imports")
PYEOF
}

get_repo () {
  local url="$1" dest="$2" name
  name="$(basename "$url" .git)"
  if [ -d "$dest/$name/.git" ]; then echo "  skip (exists): $name"; return; fi
  if [ "$FORK" = 1 ] && command -v gh >/dev/null 2>&1; then
    ( cd "$dest" && gh repo fork "$url" --clone ${GH_ORG:+--org "$GH_ORG"} ) \
      || git -C "$dest" clone --depth 1 "$url"
  else
    git -C "$dest" clone --depth 1 "$url"
  fi
}

# =====================================================================
# 1. Precision layer (permissive, pin-SAFE) - the manifest's first priority
# =====================================================================
echo ">> Installing the precision layer (pin-safe, highest leverage)"
"$PY" -m pip install mapie uncertainty-toolbox crepes UQpy SALib smt
verify_pins

# Pin-safe engines / aero / serving (no numpy/scipy bump expected). Install one
# at a time so a single bad resolver result is easy to localize.
echo ">> Installing pin-safe engines and tooling"
for pkg in mujoco pybullet PyNiteFEA cadquery build123d rotorpy aerosandbox neuralfoil pyulog mcp; do
  echo "   - $pkg"
  "$PY" -m pip install "$pkg" || echo "     (skipped: $pkg failed to install cleanly)"
done
verify_pins

# =====================================================================
# 2. Pin-RISKY heavy ML deps (OFF by default; they can move numpy/torch)
# =====================================================================
if [ "$HEAVY" = 1 ]; then
  echo ">> HEAVY=1: installing pin-risky ML deps. Strongly prefer a SEPARATE venv."
  "$PY" -m pip install pymc emukit gpytorch botorch drake segmentation-models-pytorch || true
  # restore the pins in case a heavy dep moved them, then verify (abort on failure)
  "$PY" -m pip install "numpy==2.2.6" "scipy==1.15.3" "wisdem==4.0.5"
  verify_pins
else
  echo ">> Skipping pin-risky heavy ML deps (pymc, botorch, gpytorch, drake, ...)."
  echo "   Install them in a SEPARATE venv, or re-run with HEAVY=1."
fi

echo "   note: PyChrono is conda-only -> conda install -c projectchrono pychrono"
echo "   note: FEniCS/DOLFINx is conda-only (LGPL) -> conda install -c conda-forge fenics-dolfinx"

# =====================================================================
# 3. Source repos (large; only with CLONE_REPOS=1)
# =====================================================================
if [ "$CLONE_REPOS" = 1 ]; then
  echo ">> Cloning permissive source repos into embed/"
  for r in \
    "https://github.com/scikit-learn-contrib/MAPIE" \
    "https://github.com/google-deepmind/mujoco" \
    "https://github.com/JWock82/PyNite" \
    "https://github.com/CadQuery/cadquery" \
    "https://github.com/spencerfolk/rotorpy" \
    "https://github.com/peterdsharpe/AeroSandbox" \
    "https://github.com/peterdsharpe/NeuralFoil" \
    "https://github.com/WISDEM/WISDEM" \
    "https://github.com/PX4/pyulog" \
    "https://github.com/utiasDSL/gym-pybullet-drones" \
    "https://github.com/RobotLocomotion/drake" \
    "https://github.com/PX4/PX4-Autopilot" \
    "https://github.com/gazebosim/gz-sim" ; do
    echo " - $r"; get_repo "$r" "$EMBED_DIR"
  done

  echo ">> Cloning GPL/AGPL repos into external/ (separate process ONLY, never import)"
  for r in \
    "https://gitlab.com/codeaster/src" \
    "https://github.com/Dhondtguido/CalculiX" \
    "https://github.com/ArduPilot/ardupilot" \
    "https://github.com/openscad/openscad" \
    "https://github.com/ritchie46/anaStruct" \
    "https://github.com/ultralytics/ultralytics" ; do
    echo " - $r"; get_repo "$r" "$EXTERNAL_DIR"
  done
  cat > "$EXTERNAL_DIR/README_LICENSES.txt" <<'EOF'
These tools are GPL or AGPL. Run them only as separate processes or services.
Do NOT import, vendor, or statically link any of them into the product codebase.
YOLO (ultralytics) is AGPL-3: buy a commercial license or swap to an MIT/BSD
detector before shipping it inside a product.
EOF
else
  echo ">> Skipping repo clones (GB-scale). Re-run with CLONE_REPOS=1 to fetch them."
fi

# =====================================================================
# 4. Datasets (AUTO ones only; MANUAL ones are printed, not downloaded)
# =====================================================================
echo ">> Datasets"
mkdir -p "$DATA_DIR/uiuc_propellers"
if command -v curl >/dev/null 2>&1; then
  echo " - UIUC propeller DB (auto, free for research)"
  curl -L -o "$DATA_DIR/uiuc_propellers/UIUC-propDB.zip" \
    "https://m-selig.ae.illinois.edu/props/download/UIUC-propDB.zip" \
    && ( cd "$DATA_DIR/uiuc_propellers" && unzip -oq UIUC-propDB.zip ) \
    || echo "   fetch manually: https://m-selig.ae.illinois.edu/props/download/UIUC-propDB.zip"
fi

cat <<'EOF'

  MANUAL datasets (accept terms, then download by hand):
   - NeuroBEM (best rotor+flight match): https://rpg.ifi.uzh.ch/NeuroBEM.html
   - UZH-FPV Drone Racing:               https://rpg.ifi.uzh.ch/uzh-fpv.html
   - EuRoC MAV (ETH ASL):                https://projects.asl.ethz.ch/datasets/doku.php?id=kmavvisualinertialdatasets
   - NASA PCoE Battery / CALCE / Oxford Battery (endurance calibration)
   - PX4 Flight Review public logs:      https://review.px4.io
   - NCAMP / CMH-17 composite allowables (structural)

  Every public dataset is "free for research" at best. Confirm redistribution
  rights before bundling any of it into a shipped product. Your own bench data
  (thrust stand, drop rig) is the only clean path to fidelity 1.0.
EOF

echo ">> Done. Run:  DTI_STORE_DIR=/tmp/dti .venv/bin/python -m pytest  to confirm the pins held."
