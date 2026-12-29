#!/bin/bash
# Phase 14 gate (run on the Mac, about 8 minutes): the drone flies round a scene of known things and traps and takes a
# photo with depth from each of 14 places; the model must find what is named in words, each placed within 0.5 m of Gazebo's
# truth from several of them, and must not be fooled by a painted door, dark glass or dead fronds. Prints the seconds of a
# call and the swap used, with the simulation running. Needs the VM desktop logged in and Ollama with the model.
# AGENT_MODEL=<name> tries another one; PHOTOS=<folder> scores the photos of an earlier flight and flies nothing.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 drone-vm)
MAC_IP="${MAC_IP:-192.168.64.1}"
MODEL="${AGENT_MODEL:-$(.venv/bin/python -c 'from agent.model import agent_model; print(agent_model())')}"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase14] FAIL: $1"; exit 1; }
ollama show "$MODEL" >/dev/null 2>&1 || fail "no model $MODEL; get it with: ollama pull $MODEL"
score() { (cd backend && T 900 caffeinate -i ../.venv/bin/python -m checks.eyes "$1" "$MODEL"); }

if [ -n "${PHOTOS:-}" ]; then
  score "$(cd "$PHOTOS" && pwd)" && echo "[phase14] The photos pass; only a run with its own flight is the gate" || fail "see above"
  exit
fi
STARTED=0
cleanup() { [ "$STARTED" = 1 ] && "${SSH[@]}" 'cd ~/IndependentDrone && timeout 30 simulation/phase1_down.sh' >/dev/null; }
trap cleanup EXIT
"${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null && fail "a simulation is running; stop it with simulation/phase1_down.sh on drone-vm"
scripts/deploy.sh --apply >/dev/null || fail "deploy"
(T 120 .venv/bin/python -m pytest -q >/tmp/phase14_unit.log 2>&1) & UNIT=$!
"${SSH[@]}" 'cd ~/IndependentDrone && timeout 60 simulation/phase4_build.sh --companion-only >/tmp/phase4_companion.log 2>&1 &&
  cd ros2_ws/src/drone_companion && PYTHONNOUSERSITE=1 PYTHONPATH=. timeout 60 python3 -m pytest -q -p no:cacheprovider test' || fail "companion build or unit tests"
wait "$UNIT" || fail "unit tests on the Mac (/tmp/phase14_unit.log)"
ollama stop "$MODEL" 2>/dev/null  # its loading is measured, and the flight has the memory to itself

STARTED=1
"${SSH[@]}" 'cd ~/IndependentDrone && CAMERA=1 timeout 90 simulation/phase1_up.sh && simulation/phase14_objects.sh place' || fail "could not start the simulation"
"${SSH[@]}" "timeout 45 ~/IndependentDrone/simulation/phase3_link.sh $MAC_IP" || fail "PX4 link"
PHOTOS=$(mktemp -d /tmp/phase14_photos.XXXX)
echo "[phase14] Photos in $PHOTOS"
(cd backend && T 400 caffeinate -i ../.venv/bin/python -m checks.eyes_flight "$PHOTOS") || {
  "${SSH[@]}" 'for s in drone_service supervisor camera_bridge; do echo "--- $s"; tail -n 8 /tmp/$s.log; done'
  fail "the flight"
}
score "$PHOTOS" || fail "see above"
echo "[phase14] PASS"
