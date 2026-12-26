#!/bin/bash
# Put the landing pad (a 0.5 m ArUco marker, DICT_4X4_50 id 0) on the ground, replacing
# any earlier one, or print how far the drone really is from it.
# Usage: phase4_pad.sh [east_m north_m]   (default 1.5 2.0, from the Gazebo origin)
#        phase4_pad.sh --error            (metres, from Gazebo's true positions)
set -eo pipefail
export GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1
WORLD=/world/default

position() { # model name -> "x y"
  gz model -m "$1" -p 2>/dev/null | tr -d '[]' | awk '/XYZ/ {getline; print $1, $2; exit}'
}
if [ "${1:-}" = --error ]; then
  echo "$(position x500_companion_0) $(position landing_pad)" |
    awk 'NF != 4 {exit 1} {printf "%.3f\n", sqrt(($1-$3)^2 + ($2-$4)^2)}'
  exit
fi

E="${1:-1.5}" N="${2:-2.0}"
for v in "$E" "$N"; do
  [[ "$v" =~ ^-?[0-9]+(\.[0-9]+)?$ ]] || { echo "Usage: $0 [east_m north_m] | --error" >&2; exit 2; }
done
# Drawn with thin boxes, because Ogre 1 does not reliably show textures from the model.
SDF=$(python3 - "$E" "$N" <<'PY'
import sys
import cv2
east, north = sys.argv[1:]
cells = cv2.aruco.drawMarker(cv2.aruco.Dictionary_get(cv2.aruco.DICT_4X4_50), 0, 6)
m = 0.5 / 6
def box(name, x, y, z, sx, sy, c):
    color = f'{c} {c} {c} 1'
    return (f'<visual name="{name}"><pose>{x:.4f} {y:.4f} {z} 0 0 0</pose><geometry><box>'
            f'<size>{sx:.4f} {sy:.4f} .002</size></box></geometry><material><ambient>{color}</ambient>'
            f'<diffuse>{color}</diffuse></material></visual>')
parts = [box('plate', 0, 0, .001, .8, .8, 1)]
for r in range(6):
    c = 0
    while c < 6:
        start = c
        while c < 6 and cells[r, c] == 0:
            c += 1
        if c > start:  # one box per run of black cells
            parts.append(box(f'b{r}{start}', ((start + c) / 2 - 3) * m, (2.5 - r) * m, .004,
                             (c - start) * m, m, 0))
        else:
            c += 1
print(f'<sdf version="1.9"><model name="landing_pad"><static>true</static>'
      f'<pose>{east} {north} 0 0 0 0</pose><link name="link">{"".join(parts)}</link></model></sdf>')
PY
)
call() { gz service -s "$WORLD/$1" --reqtype "$2" --reptype gz.msgs.Boolean --timeout 5000 --req "$3"; }
if gz model --list 2>/dev/null | grep -qw landing_pad; then
  call remove gz.msgs.Entity 'name: "landing_pad", type: MODEL' >/dev/null
  sleep 1
fi
call create gz.msgs.EntityFactory "sdf: '$SDF'" | grep -q true || { echo "[phase4] Could not add the pad" >&2; exit 1; }
echo "[phase4] Landing pad placed $E m east, $N m north"
