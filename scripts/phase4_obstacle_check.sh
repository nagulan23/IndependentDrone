#!/bin/bash
# Phase 5 step 1 gate (run on the Mac): the drone stops itself short of a wall that a flight
# plan points it at, and flies freely otherwise. Needs the camera simulation
# (CAMERA=1) as phase4_check.sh does; starts it if nothing is running, and stops it
# afterwards only if this script started it.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 drone-vm)
MAC_IP="${MAC_IP:-192.168.64.1}"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[obstacle] FAIL: $1"; exit 1; }

STARTED=0
cleanup() { [ "$STARTED" = 1 ] && "${SSH[@]}" 'cd ~/IndependentDrone && timeout 30 simulation/phase1_down.sh' >/dev/null; }
trap cleanup EXIT

scripts/deploy.sh --apply >/dev/null || fail "deploy"
if "${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null; then
  "${SSH[@]}" 'tmux has-session -t =obstacle_guard' 2>/dev/null ||
    fail "a simulation without the camera is running; stop it with simulation/phase1_down.sh on drone-vm"
fi
(T 60 .venv/bin/python -m pytest -q >/tmp/obstacle_backend_unit.log 2>&1) & BACKEND_UNIT=$!
"${SSH[@]}" 'cd ~/IndependentDrone && timeout 60 simulation/phase4_build.sh --companion-only >/tmp/phase4_companion.log 2>&1 &&
  cd ros2_ws/src/drone_companion && PYTHONNOUSERSITE=1 PYTHONPATH=. timeout 30 python3 -m pytest -q -p no:cacheprovider test' || fail "companion build or unit tests"
wait "$BACKEND_UNIT" || fail "backend unit tests (/tmp/obstacle_backend_unit.log)"

if ! "${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null; then
  STARTED=1
  "${SSH[@]}" 'cd ~/IndependentDrone && CAMERA=1 timeout 90 simulation/phase1_up.sh' || fail "could not start the simulation"
else
  "${SSH[@]}" 'cd ~/IndependentDrone/simulation && timeout 40 ./phase4_car.sh' || fail "could not place the car"
fi
"${SSH[@]}" "timeout 45 ~/IndependentDrone/simulation/phase3_link.sh $MAC_IP" || fail "PX4 link"
"${SSH[@]}" 'source ~/IndependentDrone/simulation/phase1_env.sh; source_ros
  for t in /camera/image_raw /lidar/scan /companion/guard; do
    timeout 20 ros2 topic echo --once --no-arr "$t" >/dev/null || { echo "no messages on $t"; exit 1; }
  done; echo "[obstacle] Lidar and guard topics are live"' || fail "ROS 2 topics"

(cd backend && T 230 ../.venv/bin/python -m checks.obstacle)
RC=$?
[ $RC = 0 ] && echo "[obstacle] PASS" || {
  echo "[obstacle] FAIL (rc=$RC)"; tail -n 15 /tmp/backend.log
  "${SSH[@]}" 'for s in px4 sim_lidar obstacle_guard; do echo "--- $s"; tail -n 8 /tmp/$s.log; done'
}
exit $RC
