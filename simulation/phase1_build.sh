#!/bin/bash
# Build px4_msgs (from this PX4 checkout's own definitions) and drone_companion.
set -eo pipefail
source "$(dirname "$0")/phase1_env.sh"
[ -d "$PX4_DIR/msg" ] || { echo "Missing $PX4_DIR" >&2; exit 1; }
source /opt/ros/humble/setup.bash

PKG="$MSGS_WS/src/px4_msgs"
[ -d "$PKG" ] || git clone --depth 1 https://github.com/PX4/px4_msgs.git "$PKG"
# Message definitions must match the firmware, so take them from PX4 itself.
rm -f "$PKG"/msg/*.msg "$PKG"/srv/*.srv
find "$PX4_DIR/msg" -name '*.msg' -not -path '*/px4_msgs_old/*' -exec cp {} "$PKG/msg/" \;
find "$PX4_DIR/srv" -name '*.srv' -exec cp {} "$PKG/srv/" \;

cd "$MSGS_WS"
colcon build --packages-select px4_msgs --parallel-workers 2
source install/setup.bash
cd "$REPO_DIR/ros2_ws"
colcon build --packages-select drone_companion
echo "[phase1] Build complete"
