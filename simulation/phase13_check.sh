#!/bin/bash
# Phase 13 gate (run on drone-vm): the cameras, the depth camera and the lidar run for 10 minutes at 9 a
# second or more with Gazebo under its memory cap, and an arch that is one mesh is measured at the right
# range by lidar and depth, opening included. Starts its own camera simulation (needs the VM desktop
# logged in) and stops it. About 12 minutes, in tmux. phase13_check.sh 60 is a try-out, never a pass.
source "$(dirname "$0")/phase1_env.sh"
fail() { echo "[phase13] FAIL: $1" >&2; exit 1; }
tmux has-session -t =px4 2>/dev/null && fail "a simulation is running; stop it with simulation/phase1_down.sh"
"$REPO_DIR/simulation/phase4_build.sh" --companion-only >/tmp/phase4_companion.log 2>&1 || fail "companion build"
(cd "$REPO_DIR/ros2_ws/src/drone_companion" &&
  PYTHONNOUSERSITE=1 PYTHONPATH=. timeout 60 python3 -m pytest -q -p no:cacheprovider test) || fail "unit tests"
source_ros || fail "workspace is not built"
trap '"$REPO_DIR/simulation/phase1_down.sh" >/dev/null 2>&1' EXIT
CAMERA=1 timeout 90 "$REPO_DIR/simulation/phase1_up.sh" || fail "could not start the simulation"
GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1 timeout -k 5 780 python3 "$REPO_DIR/simulation/phase13_check.py" "$@"
case $? in
  0) echo "[phase13] PASS" ;;
  2) echo "[phase13] Try-out finished; run it without a number for the gate"; exit 2 ;;
  *) for s in gz_sim px4 camera_bridge sim_lidar; do echo "--- $s"; grep -v gz_frame_id /tmp/$s.log | tail -n 8; done
     fail "see above" ;;
esac
