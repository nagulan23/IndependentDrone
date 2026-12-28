# Shared settings for the Phase 1 scripts. Source this file on drone-vm.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PX4_DIR="${HOME}/PX4-Autopilot"
MSGS_WS="${HOME}/px4_msgs_ws"
GZ_BRIDGE_WS="${HOME}/ros_gz_ws"
VIDEO_LIBS="${HOME}/drone_video_libs"  # aiortc, for the video node only (phase6_build.sh)
SESSIONS=(xrce_agent px4 odometry supervisor drone_service)
CAMERA_SESSIONS=(gz_sim camera_bridge tree_measurement landing_pad car_tracker car_mover sim_lidar search video)  # only with CAMERA=1 (Phase 4)
# The first start after swapping the plain and the camera drone clears PX4's sensor calibration. PX4
# then re-zeroes the barometer against GPS about 5 s later, a 488 m step. The height estimate can climb
# 1 to 2 m on the ground because of it, so the drone reports a wrong height. PX4 reads this at start.
export PX4_PARAM_SENS_BAR_AUTOCAL=0
# PX4's own limits, in case the safety supervisor fails: a little outside the supervisor's
# (simulation/worlds/companion.limits.json), then fly home. The top speed is a little inside: PX4 overshoots it.
export PX4_PARAM_GF_ACTION=3 PX4_PARAM_GF_MAX_VER_DIST=35 PX4_PARAM_GF_MAX_HOR_DIST=90
export PX4_PARAM_MPC_XY_VEL_MAX=4.7 PX4_PARAM_COM_FLT_TIME_MAX=1080
export PX4_PARAM_COM_OBL_RC_ACT=3   # the supervisor stops sending setpoints: return
export PX4_PARAM_NAV_DLL_ACT=2 PX4_PARAM_COM_DL_LOSS_T=5   # no ground station for 5 s: hover 5 s, return
export PX4_PARAM_RTL_RETURN_ALT=20  # the way home stays under the height limit
# A battery that lasts 20 minutes and really runs out; PX4's simulated one stops at 50%.
export PX4_PARAM_SIM_BAT_DRAIN=1200 PX4_PARAM_SIM_BAT_MIN_PCT=0
# Room for whole pictures between the ROS 2 nodes; without it they arrive in bursts, once a second.
export FASTRTPS_DEFAULT_PROFILES_FILE="$REPO_DIR/simulation/fastdds.xml"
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
