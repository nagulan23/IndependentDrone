#!/bin/bash
# The phase 14 scene on a textured lawn north of the start: a building with an open doorway, an open window, a
# painted door and dark glass; a palm with ripe nuts and one with dead fronds; a toy car, ball, bench, van and person.
# Usage: phase14_objects.sh [place | remove | truth]
export GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1
exec timeout 90 python3 "$(dirname "$0")/phase14_objects.py" "$@"
