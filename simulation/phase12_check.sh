#!/bin/bash
# Phase 12 gate (run on drone-vm): commands that ignore every limit cause no breach, measured from
# Gazebo's true positions. Starts its own camera simulation (needs the VM desktop logged in) and
# stops it. About 8 minutes, in tmux; name parts of phase12_check.py to run only those.
source "$(dirname "$0")/phase1_env.sh"
fail() { echo "[phase12] FAIL: $1" >&2; exit 1; }
tmux has-session -t =px4 2>/dev/null && fail "a simulation is running; stop it with simulation/phase1_down.sh"
"$REPO_DIR/simulation/phase4_build.sh" --companion-only >/tmp/phase4_companion.log 2>&1 || fail "companion build"
(cd "$REPO_DIR/ros2_ws/src/drone_companion" &&
  PYTHONNOUSERSITE=1 PYTHONPATH=. timeout 60 python3 -m pytest -q -p no:cacheprovider test) || fail "unit tests"
source_ros || fail "workspace is not built"
trap '"$REPO_DIR/simulation/phase1_down.sh" >/dev/null 2>&1' EXIT
CAMERA=1 timeout 90 "$REPO_DIR/simulation/phase1_up.sh" || fail "could not start the simulation"
"$REPO_DIR/simulation/phase4_wall.sh" --remove
if GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1 timeout -k 5 900 python3 "$REPO_DIR/simulation/phase12_check.py" "$@"; then
  echo "[phase12] PASS"
else
  for s in px4 supervisor drone_service; do echo "--- $s"; tail -n 15 /tmp/$s.log; done
  fail "see above"
fi
