#!/bin/bash
# Phase 6 gate (run on the Mac): the dashboard in a real browser (Google Chrome, no window), from a
# typed command to live video, ranked pictures, confirm, Stop and Land. Needs the camera simulation
# (CAMERA=1); starts it if nothing is running, and stops it afterwards only if this script
# started it.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 drone-vm)
MAC_IP="${MAC_IP:-192.168.64.1}"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase6] FAIL: $1"; exit 1; }

STARTED=0
cleanup() { [ "$STARTED" = 1 ] && "${SSH[@]}" 'cd ~/IndependentDrone && timeout 30 simulation/phase1_down.sh' >/dev/null; }
trap cleanup EXIT

curl -sf -m 5 "${OLLAMA_HOST:-http://localhost:11434}/api/version" >/dev/null || fail "Ollama is not running on this Mac"
scripts/deploy.sh --apply >/dev/null || fail "deploy"
if "${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null; then
  "${SSH[@]}" 'tmux has-session -t =search' 2>/dev/null ||
    fail "a simulation without the camera is running; stop it with simulation/phase1_down.sh on drone-vm"
fi
[ -d frontend/node_modules ] || (cd frontend && T 180 npm ci >/tmp/phase6_npm.log 2>&1) || fail "npm ci in frontend/ (/tmp/phase6_npm.log)"
(T 60 .venv/bin/python -m pytest -q >/tmp/phase6_unit.log 2>&1 && cd frontend && T 30 npm test >>/tmp/phase6_unit.log 2>&1 &&
  T 60 npm run build >>/tmp/phase6_unit.log 2>&1) & BACKEND_UNIT=$!
"${SSH[@]}" 'cd ~/IndependentDrone && timeout 100 simulation/phase6_build.sh && timeout 60 simulation/phase4_build.sh --companion-only >/tmp/phase4_companion.log 2>&1 &&
  source /opt/ros/humble/setup.bash && cd ros2_ws/src/drone_companion &&
  PYTHONNOUSERSITE=1 PYTHONPATH=.:$HOME/drone_video_libs:$PYTHONPATH timeout 30 python3 -m pytest -q -p no:cacheprovider test' || fail "companion build or unit tests"
wait "$BACKEND_UNIT" || fail "backend or frontend unit tests, or the build (/tmp/phase6_unit.log)"

if ! "${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null; then
  STARTED=1
  "${SSH[@]}" 'cd ~/IndependentDrone && CAMERA=1 timeout 90 simulation/phase1_up.sh' || fail "could not start the simulation"
fi
"${SSH[@]}" 'timeout 60 ~/IndependentDrone/simulation/phase5_objects.sh' || fail "could not place the objects"
"${SSH[@]}" "timeout 45 ~/IndependentDrone/simulation/phase3_link.sh $MAC_IP" || fail "PX4 link"
"${SSH[@]}" 'source ~/IndependentDrone/simulation/phase1_env.sh; source_ros
  for t in /camera/image_raw /camera/image_raw /companion/guard; do
    timeout 20 ros2 topic echo --once --no-arr "$t" >/dev/null || { echo "no messages on $t"; exit 1; }
  done; echo "[phase6] Camera and guard topics are live"' || fail "ROS 2 topics"

(cd frontend && T 570 node test_dashboard.js)
RC=$?
[ $RC = 0 ] && echo "[phase6] PASS" || {
  echo "[phase6] FAIL (rc=$RC)"; tail -n 15 /tmp/backend.log
  "${SSH[@]}" 'for s in px4 search video obstacle_guard; do echo "--- $s"; tail -n 8 /tmp/$s.log; done'
}
exit $RC
