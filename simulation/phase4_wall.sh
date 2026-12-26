#!/bin/bash
# A wall for the obstacle check: 8 m wide, 6 m tall, 0.3 m thick, facing the drone.
# Usage: phase4_wall.sh [east north]   place it (default 12 m east, 0 north)
#        phase4_wall.sh --remove
set -eo pipefail
export GZ_IP=127.0.0.1
WORLD=/world/default
remove() {
  if gz model --list 2>/dev/null | grep -qw wall; then
    gz service -s "$WORLD/remove" --reqtype gz.msgs.Entity --reptype gz.msgs.Boolean --timeout 5000 --req 'name: "wall", type: MODEL' >/dev/null
    sleep 1
  fi
}
if [ "${1:-}" = "--remove" ]; then remove; exit 0; fi
EAST="${1:-12}" NORTH="${2:-0}"
for v in "$EAST" "$NORTH"; do [[ "$v" =~ ^-?[0-9]+(\.[0-9]+)?$ ]] || { echo "Not a number: $v" >&2; exit 2; }; done
remove
SDF="<sdf version=\"1.9\"><model name=\"wall\"><static>true</static><pose>$EAST $NORTH 3 0 0 0</pose><link name=\"link\"><collision name=\"c\"><geometry><box><size>0.3 8 6</size></box></geometry></collision><visual name=\"v\"><geometry><box><size>0.3 8 6</size></box></geometry><material><ambient>.7 .6 .5 1</ambient><diffuse>.7 .6 .5 1</diffuse></material></visual></link></model></sdf>"
gz service -s "$WORLD/create" --reqtype gz.msgs.EntityFactory --reptype gz.msgs.Boolean --timeout 5000 --req "sdf: '$SDF'" | grep -q true ||
  { echo "[phase4] Could not add the wall" >&2; exit 1; }
echo "[phase4] Wall at $EAST m east, $NORTH m north"
