#!/bin/bash
# Phase 1 gate: live, valid odometry within 90 seconds. Exits non-zero on failure.
source "$(dirname "$0")/phase1_env.sh"
fail() {
  echo "[phase1] FAIL: $1" >&2
  for s in "${SESSIONS[@]}"; do echo "--- /tmp/$s.log"; tail -n 15 "/tmp/$s.log"; done >&2
  exit 1
}
source_ros || fail "workspace is not built"
for s in "${SESSIONS[@]}"; do
  tmux has-session -t "=$s" 2>/dev/null || fail "tmux session '$s' is not running"
done
timeout -k 5 90 ros2 run drone_companion odometry_check || fail "no valid live odometry"
grep -q 'position NED' /tmp/odometry.log || fail "the odometry node printed no positions"
echo "[phase1] PASS"
