#!/bin/bash
# A garden for the search check: a small red RC car, a red flower pot (to be told apart by the
# ground), a blue toy car and a red sign (1 m wide and 1 m tall, red on both faces, grey edges:
# from straight above it is a sliver, from the side it is a big red patch). Positions are metres east, north of the start.
# Usage: phase4_garden.sh [rc_east rc_north]   place them (default RC car 12 east, 27 north)
#        phase4_garden.sh --remove
#        phase4_garden.sh --truth               "drone_east drone_north rc_east rc_north"
set -eo pipefail
export GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1
WORLD=/world/default
NAMES="rc_car flower_pot toy_car red_sign"

pose() { # model -> "x y"
  gz model -m "$1" -p 2>/dev/null | tr -d '[]' | awk '/XYZ/ {getline a; split(a, p, " "); printf "%s %s\n", p[1], p[2]; exit}'
}
number() { [[ "$1" =~ ^-?[0-9]+(\.[0-9]+)?$ ]] || { echo "Not a number: $1" >&2; exit 2; }; }
remove() {
  for n in $NAMES; do
    if gz model --list 2>/dev/null | grep -qw "$n"; then
      gz service -s "$WORLD/remove" --reqtype gz.msgs.Entity --reptype gz.msgs.Boolean --timeout 5000 --req "name: \"$n\", type: MODEL" >/dev/null
    fi
  done
  sleep 1
}
case "${1:-}" in
  --remove) remove; exit ;;
  --truth)
    read -r dx dy <<<"$(pose x500_companion_0)"; read -r cx cy <<<"$(pose rc_car)"
    [ -n "$dx" ] && [ -n "$cx" ] || exit 1
    echo "$dx $dy $cx $cy"; exit ;;
esac
EAST="${1:-12}" NORTH="${2:-27}"; number "$EAST"; number "$NORTH"
remove
place() { # name kind color x y
  local sdf; sdf=$(python3 - "$@" <<'PY'
import sys
name, kind, color, x, y = sys.argv[1:]
rgb = {'red': '.85 .05 .05 1', 'blue': '.05 .1 .85 1'}[color]
def vis(n, pose, geom, mat):
    return f'<visual name="{n}"><pose>{pose}</pose><geometry>{geom}</geometry><material><ambient>{mat}</ambient><diffuse>{mat}</diffuse></material></visual><collision name="{n}"><pose>{pose}</pose><geometry>{geom}</geometry></collision>'
if kind == 'car':  # about 45 x 25 cm, the size of a big RC car
    parts = [vis('body', '0 0 .06 0 0 0', '<box><size>.45 .25 .08</size></box>', rgb),
             vis('cabin', '-.03 0 .12 0 0 0', '<box><size>.2 .2 .06</size></box>', rgb)]
    for i, (wx, wy) in enumerate([(.15, .14), (.15, -.14), (-.15, .14), (-.15, -.14)]):
        parts.append(vis(f'w{i}', f'{wx} {wy} .05 1.5708 0 0', '<cylinder><radius>.05</radius><length>.04</length></cylinder>', '.05 .05 .05 1'))
elif kind == 'sign':
    grey = '.4 .4 .4 1'
    parts = [vis('core', '0 0 .5 0 0 0', '<box><size>1 .03 1</size></box>', grey),
             vis('front', '0 .0175 .5 0 0 0', '<box><size>1 .004 1</size></box>', rgb),
             vis('back', '0 -.0175 .5 0 0 0', '<box><size>1 .004 1</size></box>', rgb)]
else:  # a flower pot
    parts = [vis('pot', '0 0 .15 0 0 0', '<cylinder><radius>.15</radius><length>.3</length></cylinder>', rgb)]
print(f'<sdf version="1.9"><model name="{name}"><static>true</static><pose>{x} {y} 0 0 0 0</pose><link name="link">{"".join(parts)}</link></model></sdf>')
PY
)
  gz service -s "$WORLD/create" --reqtype gz.msgs.EntityFactory --reptype gz.msgs.Boolean --timeout 5000 --req "sdf: '$sdf'" | grep -q true ||
    { echo "[phase4] Could not add $1" >&2; exit 1; }
}
place rc_car car red "$EAST" "$NORTH"
place flower_pot pot red 3 20
place toy_car car blue 20 32
place red_sign sign red 16 23
echo "[phase4] Garden: red RC car at $EAST east, $NORTH north; red flower pot at 3, 20; blue toy car at 20, 32; red sign at 16, 23"
