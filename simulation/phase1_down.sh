#!/bin/bash
# Stop the Phase 1 tmux sessions and the Gazebo server they started.
source "$(dirname "$0")/phase1_env.sh"
if tmux has-session -t "=px4" 2>/dev/null; then
  tmux send-keys -t "=px4:" "shutdown" Enter
  sleep 3
fi
for s in gz_gui "${SESSIONS[@]}" "${CAMERA_SESSIONS[@]}"; do tmux kill-session -t "=$s" 2>/dev/null; done
# Gazebo outlives the px4 session. Stop it only if phase1_up.sh started it.
for pid in $(pgrep -f 'gz sim'); do
  if tr '\0' '\n' 2>/dev/null < "/proc/$pid/environ" | grep -qx 'PHASE1_SIM=1'; then
    kill "$pid"
  fi
done
for _ in 1 2 3 4 5; do pgrep -f 'gz sim|bin/px4' >/dev/null || break; sleep 1; done
if pgrep -af 'gz sim|bin/px4'; then
  echo "[phase1] The processes above are still running" >&2; exit 1
fi
echo "[phase1] Stopped"
