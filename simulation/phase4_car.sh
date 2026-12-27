#!/bin/bash
# The red car, and a blue one as a decoy, for the gimbal camera check.
# Usage: phase4_car.sh [east north]       place the red car (default -12 5, behind the drone)
#        phase4_car.sh --drive ve vn [s]  move it at ve, vn m/s for s seconds (default 40)
#        phase4_car.sh --stop             stop it moving
#        phase4_car.sh --truth            "drone_x drone_y drone_yaw_deg car_x car_y" from Gazebo
set -eo pipefail
export GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1
WORLD=/world/default
HERE="$(cd "$(dirname "$0")" && pwd)"

pose() { # model -> "x y yaw_degrees"
  gz model -m "$1" -p 2>/dev/null | tr -d '[]' | awk '/XYZ/ {getline a; getline b; split(a, p, " "); split(b, r, " "); printf "%s %s %.1f\n", p[1], p[2], r[3] * 57.29578; exit}'
}
number() { [[ "$1" =~ ^-?[0-9]+(\.[0-9]+)?$ ]] || { echo "Not a number: $1" >&2; exit 2; }; }

case "${1:-}" in
  --truth)
    read -r dx dy dyaw <<<"$(pose x500_companion_0)"
    read -r cx cy _ <<<"$(pose red_car)"
    [ -n "$dx" ] && [ -n "$cx" ] || exit 1
    echo "$dx $dy $dyaw $cx $cy"; exit ;;
  --stop)
    tmux kill-session -t =car_mover 2>/dev/null || true; exit 0 ;;
  --drive)
    number "${2:?}"; number "${3:?}"; SECONDS_RUN="${4:-40}"; number "$SECONDS_RUN"
    tmux kill-session -t =car_mover 2>/dev/null || true
    read -r X Y _ <<<"$(pose red_car)"
    tmux new-session -d -s car_mover "python3 '$HERE/drive_model.py' red_car $X $Y $2 $3 $SECONDS_RUN > /tmp/car_mover.log 2>&1"
    exit ;;
esac

EAST="${1:--12}" NORTH="${2:-5}"
number "$EAST"; number "$NORTH"
"$0" --stop
car() { # name color x y
  python3 - "$@" <<'PY'
import sys
name, color, x, y = sys.argv[1:]
rgb = {'red': '.85 .05 .05 1', 'blue': '.05 .1 .85 1'}[color]
# The lidar sees the car, but nothing bumps into it: it is driven by setting its place 10 times a second,
# which gives no real contact, and a drone told to land above it must reach the ground.
NO_CONTACT = '<surface><contact><collide_bitmask>0</collide_bitmask></contact></surface>'
def visual(n, pose, geometry, material):
    return f'<visual name="{n}"><pose>{pose}</pose><geometry>{geometry}</geometry><material><ambient>{material}</ambient><diffuse>{material}</diffuse></material></visual><collision name="{n}"><pose>{pose}</pose><geometry>{geometry}</geometry>{NO_CONTACT}</collision>'
box = lambda sx, sy, sz: f'<box><size>{sx} {sy} {sz}</size></box>'
parts = [visual('body', '0 0 .55 0 0 0', box(4, 1.8, .7), rgb),
         visual('cabin', '-.2 0 1.1 0 0 0', box(2, 1.7, .5), rgb)]
for i, (wx, wy) in enumerate([(1.3, .95), (1.3, -.95), (-1.3, .95), (-1.3, -.95)]):
    parts.append(visual(f'wheel{i}', f'{wx} {wy} .3 1.5708 0 0',
                        '<cylinder><radius>.3</radius><length>.25</length></cylinder>', '.05 .05 .05 1'))
print(f'<sdf version="1.9"><model name="{name}"><static>true</static><pose>{x} {y} 0 0 0 0</pose>'
      f'<link name="link">{"".join(parts)}</link></model></sdf>')
PY
}
place() { # name color x y
  local sdf; sdf=$(car "$@")
  if gz model --list 2>/dev/null | grep -qw "$1"; then
    gz service -s "$WORLD/remove" --reqtype gz.msgs.Entity --reptype gz.msgs.Boolean --timeout 5000 --req "name: \"$1\", type: MODEL" >/dev/null
    sleep 1
  fi
  gz service -s "$WORLD/create" --reqtype gz.msgs.EntityFactory --reptype gz.msgs.Boolean --timeout 5000 --req "sdf: '$sdf'" | grep -q true ||
    { echo "[phase4] Could not add $1" >&2; exit 1; }
}
place red_car red "$EAST" "$NORTH"
place blue_car blue 8 -7
echo "[phase4] Red car $EAST m east, $NORTH m north; blue decoy at 8, -7"
