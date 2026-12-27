# Shared settings for the Phase 1 scripts. Source this file on drone-vm.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PX4_DIR="${HOME}/PX4-Autopilot"
MSGS_WS="${HOME}/px4_msgs_ws"
GZ_BRIDGE_WS="${HOME}/ros_gz_ws"
VIDEO_LIBS="${HOME}/drone_video_libs"  # aiortc, for the video node only (phase6_build.sh)
SESSIONS=(xrce_agent px4 odometry)
CAMERA_SESSIONS=(gz_sim camera_bridge tree_measurement landing_pad car_tracker car_mover sim_lidar obstacle_guard search video)  # only with CAMERA=1 (Phase 4)
# The first start after swapping the plain and the camera drone clears PX4's sensor calibration. PX4
# then re-zeroes the barometer against GPS about 5 s later, a 488 m step. The height estimate can climb
# 1 to 2 m on the ground because of it, so the drone reports a wrong height. PX4 reads this at start.
export PX4_PARAM_SENS_BAR_AUTOCAL=0
export PATH="${HOME}/.local/bin:${PATH}"
export LD_LIBRARY_PATH="${HOME}/.local/lib:${LD_LIBRARY_PATH:-}"

source_ros() {
  local f
  for f in /opt/ros/humble/setup.bash "$MSGS_WS/install/setup.bash" "$REPO_DIR/ros2_ws/install/setup.bash"; do
    [ -f "$f" ] || { echo "[phase1] Missing $f" >&2; return 1; }
    source "$f"
  done
}

# Sets XAUTH for the VM desktop session, which Gazebo needs for its window and cameras.
find_desktop() {
  XAUTH=$(ls /run/user/"$(id -u)"/.mutter-Xwaylandauth.* 2>/dev/null | head -1)
  [ -n "$XAUTH" ] || { echo "No desktop session; log in on the VM desktop first" >&2; return 1; }
}
