#!/bin/bash
# Put one tree of a known height 15 m in front of the drone, replacing any earlier one.
# Usage: phase4_tree.sh [height_m]   (default 6)
set -eo pipefail
H="${1:-6}"
[[ "$H" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "Usage: $0 [height_m]" >&2; exit 2; }
export GZ_IP=127.0.0.1
WORLD=/world/default
SDF=$(awk -v h="$H" 'BEGIN {
  trunk = h / 3; canopy = h - trunk
  brown = "<material><ambient>.35 .2 .08 1</ambient><diffuse>.35 .2 .08 1</diffuse></material>"
  green = "<material><ambient>.05 .5 .08 1</ambient><diffuse>.05 .5 .08 1</diffuse></material>"
  printf "<sdf version=\"1.9\"><model name=\"tree\"><static>true</static><pose>15 0 0 0 0 0</pose><link name=\"link\">"
  printf "<visual name=\"trunk\"><pose>0 0 %.3f 0 0 0</pose><geometry><cylinder><radius>.15</radius><length>%.3f</length></cylinder></geometry>%s</visual>", (trunk + .3) / 2, trunk + .3, brown
  printf "<collision name=\"trunk\"><pose>0 0 %.3f 0 0 0</pose><geometry><cylinder><radius>.15</radius><length>%.3f</length></cylinder></geometry></collision>", (trunk + .3) / 2, trunk + .3
  printf "<visual name=\"canopy\"><pose>0 0 %.3f 0 0 0</pose><geometry><ellipsoid><radii>1.3 1.3 %.3f</radii></ellipsoid></geometry>%s</visual>", trunk + canopy / 2, canopy / 2, green
  # A mesh, because the lidar reads the far side of an ellipsoid on some rays.
  printf "<collision name=\"canopy\"><pose>0 0 %.3f 0 0 0</pose><geometry><mesh><uri>model://ball/meshes/ball.obj</uri><scale>1.3 1.3 %.3f</scale></mesh></geometry></collision>", trunk + canopy / 2, canopy / 2
  printf "</link></model></sdf>"
}')
call() { gz service -s "$WORLD/$1" --reqtype "$2" --reptype gz.msgs.Boolean --timeout 5000 --req "$3"; }
if gz model --list 2>/dev/null | grep -qw tree; then
  call remove gz.msgs.Entity 'name: "tree", type: MODEL' >/dev/null
  sleep 1
fi
call create gz.msgs.EntityFactory "sdf: '$SDF'" | grep -q true || { echo "[phase4] Could not add the tree" >&2; exit 1; }
echo "[phase4] Tree of $H m placed 15 m ahead"
