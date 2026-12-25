#!/bin/bash
# Phase 2 gate: PX4 takes off, climbs about 2.5 m, lands. Run after phase1_up.sh.
source "$(dirname "$0")/phase1_env.sh"
source_ros || { echo "[phase2] FAIL: workspace is not built" >&2; exit 1; }
for s in "${SESSIONS[@]}"; do
  tmux has-session -t "=$s" 2>/dev/null || { echo "[phase2] FAIL: tmux session '$s' is not running (run phase1_up.sh)" >&2; exit 1; }
done
if timeout -k 5 100 ros2 run drone_companion flight_check; then
  echo "[phase2] PASS"
else
  echo "[phase2] FAIL" >&2; tail -n 15 /tmp/px4.log >&2; exit 1
fi
