#!/bin/bash
# Phase 10 gate (run on the Mac): takeoffs are reliable and the vision nodes get the pictures.
# 1. The Phase 2 check (plain drone) and the Phase 3 check (camera drone) pass RUNS times in a row
#    (default 20), each from a fresh simulation, and PX4's logs show the reported height matching
#    Gazebo's in every flight.
# 2. During a sweep every vision node gets at least 9 of 10 pictures.
# Takes about 40 minutes; PART=takeoff or PART=pictures runs one half (pictures: about 2 minutes).
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 drone-vm)
MAC_IP="${MAC_IP:-192.168.64.1}"
RUNS="${RUNS:-20}"
PART="${PART:-all}"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase10] FAIL: $1"; exit 1; }
vm() { "${SSH[@]}" "cd ~/IndependentDrone && $1"; }

# An idle Mac would go to sleep part-way and freeze the test and the VM. Ends with this script.
caffeinate -i -w $$ &

vm 'tmux has-session -t =px4' 2>/dev/null && fail "a simulation is running; stop it with simulation/phase1_down.sh on drone-vm"
trap 'vm "timeout 30 simulation/phase1_down.sh" >/dev/null 2>&1' EXIT
scripts/deploy.sh --apply >/dev/null || fail "deploy"
vm 'timeout 60 simulation/phase4_build.sh --companion-only >/tmp/phase4_companion.log 2>&1' || fail "companion build"

# One check from a fresh start: attempt <name> <log> <camera 0|1> <command>. Counts it and goes on.
PASSED=0
attempt() {
  vm "CAMERA=$3 timeout 90 simulation/phase1_up.sh" >"$2" 2>&1 || { tail -n 5 "$2"; fail "could not start the simulation"; }
  if "${@:4}" >>"$2" 2>&1; then PASSED=$((PASSED + 1)); else echo "[phase10] $1 failed: $(grep -m1 FAIL "$2" | cut -c1-160)"; fi
  vm 'timeout 30 simulation/phase1_down.sh' >/dev/null || fail "could not stop the simulation"
}

if [ "$PART" != pictures ]; then
  SINCE=$(vm 'date +%s')
  # PX4 clears its settings at the first start after the plain and the camera drone are swapped, and
  # that start is the one where takeoffs failed. Taking turns makes every start such a start.
  for i in $(seq 1 "$RUNS"); do
    attempt "Phase 2, run $i" /tmp/phase10_phase2.log 0 vm 'timeout 150 simulation/phase2_check.sh'
    attempt "Phase 3, run $i" /tmp/phase10_phase3.log 1 scripts/phase3_check.sh
    echo "[phase10] after run $i of $RUNS: $PASSED of $((2 * i)) takeoff checks passed"
  done
  vm "timeout 120 python3 simulation/height_check.py $SINCE $((2 * RUNS))"; HEIGHTS=$?
  [ "$PASSED" = $((2 * RUNS)) ] || fail "$PASSED of $((2 * RUNS)) takeoff checks passed"
  [ "$HEIGHTS" = 0 ] || fail "reported height"
fi

if [ "$PART" != takeoff ]; then
  vm 'CAMERA=1 timeout 90 simulation/phase1_up.sh' || fail "could not start the camera simulation"
  vm "timeout 45 simulation/phase3_link.sh $MAC_IP" || fail "PX4 link"
  (cd backend && T 160 ../.venv/bin/python -m checks.pictures) || fail "pictures"
fi
echo "[phase10] PASS"
