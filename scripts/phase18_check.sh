#!/bin/bash
# Phase 18 gate (run on the Mac, about 25 minutes, in the background): the unit tests; the check per find on the saved cut-outs
# (checks.assess: no wrong thing clear, no right one dropped); then, in the camera simulation, the timing flight (checks.overlap_flight:
# overlapping turning and judging must be faster than waiting, with the toy car found once) and the reaction flight twice
# (checks.react_flight: 'first' stops at the toy car in under 60% of a whole turn, 'mine' asks and "Keep looking" visits every view).
# Needs the VM desktop logged in, and Ollama with the model. Keep the Mac free of other heavy work: a busy Mac slows the simulator.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 drone-vm)
MAC_IP="${MAC_IP:-192.168.64.1}"
MODEL="${AGENT_VISION_MODEL:-qwen3.5:4b}"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase18] FAIL: $1"; exit 1; }
ollama show "$MODEL" >/dev/null 2>&1 || fail "no model $MODEL; get it with: ollama pull $MODEL"
STARTED=0
cleanup() { [ "$STARTED" = 1 ] && "${SSH[@]}" 'cd ~/IndependentDrone && timeout 30 simulation/phase1_down.sh' >/dev/null; }
trap cleanup EXIT
"${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null && fail "a simulation is running; stop it with simulation/phase1_down.sh on drone-vm"
scripts/deploy.sh --apply >/dev/null || fail "deploy"
(T 300 .venv/bin/python -m pytest -q >/tmp/phase18_unit.log 2>&1) & UNIT=$!
"${SSH[@]}" 'cd ~/IndependentDrone && timeout 60 simulation/phase4_build.sh --companion-only >/tmp/phase4_companion.log 2>&1 &&
  cd ros2_ws/src/drone_companion && PYTHONNOUSERSITE=1 PYTHONPATH=. timeout 60 python3 -m pytest -q -p no:cacheprovider test' || fail "companion build or unit tests"
wait "$UNIT" || fail "unit tests on the Mac (/tmp/phase18_unit.log)"
(cd backend && T 900 ../.venv/bin/python -m checks.assess test_photos/finds "$MODEL") || fail "the check per find (checks.assess)"

STARTED=1
"${SSH[@]}" 'cd ~/IndependentDrone && CAMERA=1 timeout 90 simulation/phase1_up.sh && simulation/phase14_objects.sh place' || fail "could not start the simulation"
"${SSH[@]}" "timeout 45 ~/IndependentDrone/simulation/phase3_link.sh $MAC_IP" || fail "PX4 link"
# Two model calls on the ground: a cold model loading mid-flight once cost the link to the Mac.
for _ in 1 2; do ollama run "$MODEL" "ok" >/dev/null 2>&1; done
(cd backend && T 600 ../.venv/bin/python -m checks.overlap_flight) || fail "timing flight (checks.overlap_flight)"
for run in 1 2; do
  (cd backend && T 900 ../.venv/bin/python -m checks.react_flight) || fail "reaction flight $run (checks.react_flight)"
done
echo "[phase18] PASS"
