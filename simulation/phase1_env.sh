# Shared settings for the Phase 1 scripts. Source this file on drone-vm.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PX4_DIR="${HOME}/PX4-Autopilot"
MSGS_WS="${HOME}/px4_msgs_ws"
SESSIONS=(xrce_agent px4 odometry)
export PATH="${HOME}/.local/bin:${PATH}"
export LD_LIBRARY_PATH="${HOME}/.local/lib:${LD_LIBRARY_PATH:-}"

source_ros() {
  local f
  for f in /opt/ros/humble/setup.bash "$MSGS_WS/install/setup.bash" "$REPO_DIR/ros2_ws/install/setup.bash"; do
    [ -f "$f" ] || { echo "[phase1] Missing $f" >&2; return 1; }
    source "$f"
  done
}
