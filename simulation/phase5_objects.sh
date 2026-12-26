#!/bin/bash
# Realistic test objects on a green lawn: a white van, a person, and a house with an open and a
# closed door. Moves the red car (phase4_car.sh) in among them. Positions are metres east, north.
# Usage: phase5_objects.sh           place them
#        phase5_objects.sh --remove  take them away and put the red car back
#        phase5_objects.sh --truth   "van_e van_n person_e person_n car_e car_n" from Gazebo
set -eo pipefail
export GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1
WORLD=/world/default
HERE="$(cd "$(dirname "$0")" && pwd)"
pose() { gz model -m "$1" -p 2>/dev/null | tr -d '[]' | awk '/XYZ/ {getline a; split(a, p, " "); printf "%s %s ", p[1], p[2]; exit}'; }
remove() {
  local there; there=$(gz model --list 2>/dev/null)
  for n in lawn van person house; do
    grep -qw "p5_$n" <<<"$there" || continue
    gz service -s "$WORLD/remove" --reqtype gz.msgs.Entity --reptype gz.msgs.Boolean --timeout 5000 --req "name: \"p5_$n\", type: MODEL" >/dev/null
  done
  sleep 1
}
place() { # name east north [heading]
  local sdf; sdf=$(python3 "$HERE/phase5_objects.py" "$@")
  gz service -s "$WORLD/create" --reqtype gz.msgs.EntityFactory --reptype gz.msgs.Boolean --timeout 5000 --req "sdf: '$sdf'" | grep -q true ||
    { echo "[phase5] Could not add $1" >&2; exit 1; }
}
case "${1:-}" in
  --remove) remove; "$HERE/phase4_car.sh"; exit ;;
  --truth) T="$(pose p5_van)$(pose p5_person)$(pose red_car)"; [ "$(wc -w <<<"$T")" = 6 ] || exit 1; echo "$T"; exit ;;
  "") ;;
  *) echo "Usage: $0 [--remove | --truth]" >&2; exit 2 ;;
esac
remove
place lawn 0 20
place van 4 21 30
place person 11 32 -90
place house 8 50 -90
"$HERE/phase4_car.sh" 17 24
echo "[phase5] Lawn, white van at 4 east 21 north, person at 11, 32, house at 8, 50 (doors facing south)"
