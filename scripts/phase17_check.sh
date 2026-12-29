#!/bin/bash
# Phase 17 gate (run on the Mac, about 10 minutes): the drone flies round a wall and a tree, over and behind a building, round
# a palm's measured crown, back from a van that does not fit into the picture, and out from under a roof. By Gazebo's truth it
# must reach every planned view within 1 m and never come within 2 m of anything, thin leaves included; and when a ball is
# taken away while the drone approaches it, the skill must raise Lost. Needs the VM desktop logged in, and Ollama with the model.
# PARTS="wall lost" flies only those and is never the gate.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 drone-vm)
MAC_IP="${MAC_IP:-192.168.64.1}"
MODEL="${AGENT_MODEL:-$(.venv/bin/python -c 'from agent.model import agent_model; print(agent_model())')}"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase17] FAIL: $1"; exit 1; }
ollama show "$MODEL" >/dev/null 2>&1 || fail "no model $MODEL; get it with: ollama pull $MODEL"
STARTED=0
cleanup() { [ "$STARTED" = 1 ] && "${SSH[@]}" 'cd ~/IndependentDrone && simulation/phase17_truth.sh stop; timeout 30 simulation/phase1_down.sh' >/dev/null; }
trap cleanup EXIT
"${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null && fail "a simulation is running; stop it with simulation/phase1_down.sh on drone-vm"
scripts/deploy.sh --apply >/dev/null || fail "deploy"
(T 300 .venv/bin/python -m pytest -q >/tmp/phase17_unit.log 2>&1) & UNIT=$!
"${SSH[@]}" 'cd ~/IndependentDrone && timeout 60 simulation/phase4_build.sh --companion-only >/tmp/phase4_companion.log 2>&1 &&
  cd ros2_ws/src/drone_companion && PYTHONNOUSERSITE=1 PYTHONPATH=. timeout 60 python3 -m pytest -q -p no:cacheprovider test' || fail "companion build or unit tests"
wait "$UNIT" || fail "unit tests on the Mac (/tmp/phase17_unit.log)"

STARTED=1
"${SSH[@]}" 'cd ~/IndependentDrone && CAMERA=1 timeout 90 simulation/phase1_up.sh && simulation/phase14_objects.sh place && simulation/phase17_truth.sh place' || fail "could not start the simulation"
"${SSH[@]}" "timeout 45 ~/IndependentDrone/simulation/phase3_link.sh $MAC_IP" || fail "PX4 link"
"${SSH[@]}" 'cd ~/IndependentDrone && simulation/phase17_truth.sh start' || fail "Gazebo's truth"
(cd backend && T 1260 ../.venv/bin/python -m checks.around ${PARTS:-}) || {
  "${SSH[@]}" 'for s in drone_service supervisor sim_lidar; do echo "--- $s"; tail -n 8 /tmp/$s.log; done'
  fail "see above"
}
[ -z "${PARTS:-}" ] && echo "[phase17] PASS" || echo "[phase17] These parts pass; only a run of all is the gate"
