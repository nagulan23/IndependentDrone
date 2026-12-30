#!/bin/bash
# Start the agent, PX4 SITL with headless Gazebo, the odometry node, the safety supervisor and the
# drone service in tmux.
# CAMERA=1 (Phase 4) flies the camera drone and adds the camera bridge and vision node.
# GUI=1 also opens the Gazebo window in the VM desktop.
set -eo pipefail
source "$(dirname "$0")/phase1_env.sh"
source_ros
command -v MicroXRCEAgent >/dev/null || { echo "MicroXRCEAgent not found" >&2; exit 1; }
for s in "${SESSIONS[@]}" "${CAMERA_SESSIONS[@]}"; do
  if tmux has-session -t "=$s" 2>/dev/null; then
    echo "tmux session '$s' already exists; run phase1_down.sh first" >&2; exit 1
  fi
done

if pgrep -f 'bin/px4|gz sim' >/dev/null; then
  echo "PX4 or Gazebo is already running outside tmux; stop it first" >&2; exit 1
fi

ENV="source '$REPO_DIR/simulation/phase1_env.sh'; source_ros"
start() { tmux new-session -d -s "$1" "bash -c \"$ENV; $2\" > /tmp/$1.log 2>&1"; }

start_camera_sim() {
  # Camera sensors need a display here: Ogre2 cannot render in this VM (it hangs and
  # eats all memory), so use Ogre 1 on the desktop session, with a memory cap.
  find_desktop
  local gz_dir="$PX4_DIR/Tools/simulation/gz" build="$PX4_DIR/build/px4_sitl_default"
  # Without this library the depth camera draws the ground over what stands on it; see depth_clip.cc.
  g++ -std=c++14 -O2 -shared -fPIC -o /tmp/depth_clip.so "$REPO_DIR/simulation/depth_clip.cc" $(pkg-config --cflags --libs OGRE) -ldl
  start gz_sim "PHASE1_SIM=1 GZ_IP=127.0.0.1 DISPLAY=:0 XAUTHORITY='$XAUTH' \
    GZ_SIM_RESOURCE_PATH='$REPO_DIR/simulation/models:$gz_dir/models' \
    GZ_SIM_SYSTEM_PLUGIN_PATH='$build/src/modules/simulation/gz_plugins' \
    GZ_SIM_SERVER_CONFIG_PATH='$PX4_DIR/src/modules/simulation/gz_bridge/server.config' \
    exec systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=0 \
    env LD_PRELOAD=/tmp/depth_clip.so gz sim --verbose=1 -r -s --render-engine ogre '$REPO_DIR/simulation/worlds/companion.sdf'"
  for _ in $(seq 1 30); do
    GZ_IP=127.0.0.1 gz model --list 2>/dev/null | grep -q x500_companion_0 && break
    sleep 1
  done
  "$REPO_DIR/simulation/phase4_tree.sh" "${TREE_HEIGHT:-6}"
  "$REPO_DIR/simulation/phase4_pad.sh"
  "$REPO_DIR/simulation/phase4_car.sh"
  # The gimbal airframe (4019, the x500 plus gimbal settings) and the normal working folder; PX4 attaches to the drone
  # that is already in the world.
  start px4 "cd '$build/rootfs' && PHASE1_SIM=1 HEADLESS=1 GZ_IP=127.0.0.1 PX4_GZ_STANDALONE=1 \
    PX4_SYS_AUTOSTART=4019 PX4_GZ_MODEL_NAME=x500_companion_0 exec '$build/bin/px4'"
  # PYTHONNOUSERSITE: ~/.local has NumPy 2, which breaks the system OpenCV and cv_bridge.
  start camera_bridge "source '$GZ_BRIDGE_WS/install/setup.bash'; GZ_IP=127.0.0.1 \
    exec ros2 run ros_gz_bridge parameter_bridge \
    '/companion/camera/image@sensor_msgs/msg/Image[gz.msgs.Image' \
    '/companion/camera/camera_info@sensor_msgs/msg/CameraInfo[gz.msgs.CameraInfo' \
    '/companion/down_camera/image@sensor_msgs/msg/Image[gz.msgs.Image' \
    '/companion/down_camera/camera_info@sensor_msgs/msg/CameraInfo[gz.msgs.CameraInfo' \
    '/companion/depth/image@sensor_msgs/msg/Image[gz.msgs.Image' \
    '/companion/lidar/points@sensor_msgs/msg/PointCloud2[gz.msgs.PointCloudPacked' \
    '/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock' \
    --ros-args -r /companion/camera/image:=/camera/image_raw \
    -r /companion/depth/image:=/camera/depth -r /companion/lidar/points:=/lidar/points \
    -r /companion/camera/camera_info:=/camera/camera_info \
    -r /companion/down_camera/image:=/down_camera/image_raw \
    -r /companion/down_camera/camera_info:=/down_camera/camera_info"
  start tree_measurement "PYTHONNOUSERSITE=1 exec ros2 run drone_companion tree_measurement_node"
  start landing_pad "PYTHONNOUSERSITE=1 exec ros2 run drone_companion landing_pad_node"
  start car_tracker "PYTHONNOUSERSITE=1 exec ros2 run drone_companion car_tracker_node"
  start search "PYTHONNOUSERSITE=1 exec ros2 run drone_companion search_node"
  start sim_lidar "PYTHONNOUSERSITE=1 exec ros2 run drone_companion sim_lidar_node"
  if [ -f "$VIDEO_LIBS/.installed" ]; then
    start video "PYTHONNOUSERSITE=1 PYTHONPATH='$VIDEO_LIBS':\\\$PYTHONPATH exec ros2 run drone_companion video_node"
  else
    echo "[phase1] No live video: run simulation/phase6_build.sh once to add it"
  fi
}

start xrce_agent "exec MicroXRCEAgent udp4 -p 8888"
# PHASE1_SIM marks the Gazebo server so phase1_down.sh stops only this one.
if [ "${CAMERA:-0}" = 1 ]; then
  start_camera_sim
else
  start px4 "PHASE1_SIM=1 HEADLESS=1 exec '$REPO_DIR/simulation/launch_simulation.sh' headless"
fi
start odometry "exec ros2 run drone_companion odometry_subscriber"
LIMITS="${LIMITS_FILE:-$REPO_DIR/simulation/worlds/companion.limits.json}"
start supervisor "PYTHONNOUSERSITE=1 LIMITS_FILE='$LIMITS' exec ros2 run drone_companion supervisor_node"
start drone_service "PYTHONNOUSERSITE=1 exec ros2 run drone_companion drone_service"
if [ "${GUI:-0}" = 1 ]; then
  # Opt-in: show Gazebo in the VM desktop (the UTM window). PX4's own GUI launch
  # crashes in this VM (Ogre2 on virtio GL), so run the GUI separately with Ogre 1.
  find_desktop
  tmux has-session -t "=gz_gui" 2>/dev/null && tmux kill-session -t "=gz_gui"
  for _ in $(seq 1 30); do gz topic -l 2>/dev/null | grep -q /world/default/ && break; sleep 1; done
  start gz_gui "PHASE1_SIM=1 DISPLAY=:0 XAUTHORITY='$XAUTH' GZ_SIM_RESOURCE_PATH='$REPO_DIR/simulation/models:$PX4_DIR/Tools/simulation/gz/models' exec gz sim -g --render-engine ogre"
  echo "[phase1] Gazebo GUI started in the VM desktop"
fi
# No flight without the supervisor. It answers 503 until PX4 gives a position.
for _ in $(seq 1 20); do
  CODE=$(curl -s -o /dev/null -m 1 -w '%{http_code}' http://127.0.0.1:8101/supervisor || true)
  [ "$CODE" = 000 ] || break
  sleep 0.5
done
[ "$CODE" != 000 ] || { echo "The safety supervisor did not start; see /tmp/supervisor.log" >&2; exit 1; }
echo "[phase1] Started: ${SESSIONS[*]}. Logs: /tmp/<session>.log"
