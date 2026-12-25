#!/bin/bash
# Start the agent, PX4 SITL with headless Gazebo, and the odometry node in tmux.
set -eo pipefail
source "$(dirname "$0")/phase1_env.sh"
source_ros
command -v MicroXRCEAgent >/dev/null || { echo "MicroXRCEAgent not found" >&2; exit 1; }
for s in "${SESSIONS[@]}"; do
  if tmux has-session -t "=$s" 2>/dev/null; then
    echo "tmux session '$s' already exists; run phase1_down.sh first" >&2; exit 1
  fi
done

if pgrep -f 'bin/px4|gz sim' >/dev/null; then
  echo "PX4 or Gazebo is already running outside tmux; stop it first" >&2; exit 1
fi

ENV="source '$REPO_DIR/simulation/phase1_env.sh'; source_ros"
start() { tmux new-session -d -s "$1" "bash -c \"$ENV; $2\" > /tmp/$1.log 2>&1"; }
start xrce_agent "exec MicroXRCEAgent udp4 -p 8888"
# PHASE1_SIM marks the Gazebo server so phase1_down.sh stops only this one.
start px4 "PHASE1_SIM=1 HEADLESS=1 exec '$REPO_DIR/simulation/launch_simulation.sh' headless"
start odometry "exec ros2 run drone_companion odometry_subscriber"
echo "[phase1] Started: ${SESSIONS[*]}. Logs: /tmp/<session>.log"
