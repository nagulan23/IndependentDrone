#!/bin/bash
# Build ros_gz_bridge for Gazebo Harmonic, then drone_companion.
# The apt ros_gz_bridge for Humble targets Gazebo Fortress, and there is no arm64
# Harmonic package, so it is built here from pinned commits. The build tree goes in
# /dev/shm (RAM) because the VM disk is nearly full. Run it in tmux; see CLAUDE.md.
set -eo pipefail
source "$(dirname "$0")/phase1_env.sh"
source /opt/ros/humble/setup.bash
export GZ_VERSION=harmonic
BUILD=/dev/shm/ros_gz_build

fetch() { # name url commit
  local d="$GZ_BRIDGE_WS/src/$1"
  if [ "$(git -C "$d" rev-parse HEAD 2>/dev/null)" = "$3" ]; then return; fi
  [ -d "$d" ] || git init -q "$d"
  git -C "$d" fetch -q --depth 1 "$2" "$3"
  git -C "$d" checkout -q "$3"
}
fetch ros_gz https://github.com/gazebosim/ros_gz.git 5173b3c71ea1de218d671a508cf6ef973cbd7f0f &
fetch actuator_msgs https://github.com/rudislabs/actuator_msgs.git 4594004f568b81aa5222c02f4784e6be6baa81ba &
fetch gps_umd https://github.com/swri-robotics/gps_umd.git 747a04a1383918202ec990c95f403ec5ebc4178f &
fetch vision_msgs https://github.com/ros-perception/vision_msgs.git a486eb3d52da1131e372190f37bb2af5f77fdcdd &
fetch marine_msgs https://github.com/apl-ocean-engineering/marine_msgs.git 14bddb417a51767600e3feada3bc7fc378d0e6f9 &
for job in $(jobs -p); do wait "$job"; done

cd "$GZ_BRIDGE_WS"
if [ "${1:-}" != --companion-only ]; then
  MAKEFLAGS=-j2 nice colcon --log-base "$BUILD/log" build --build-base "$BUILD" --parallel-workers 2 \
    --packages-up-to ros_gz_bridge \
    --cmake-args -DBUILD_TESTING=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_DO_STRIP=1
  rm -rf "$BUILD"
fi
source "$GZ_BRIDGE_WS/install/setup.bash"
source "$MSGS_WS/install/setup.bash"
cd "$REPO_DIR/ros2_ws"
colcon build --packages-select drone_companion
echo "[phase4] Build complete"
