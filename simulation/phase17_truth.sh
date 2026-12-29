#!/bin/bash
# Gazebo's truth for the phase 17 check: where the drone was and how close it came to anything.
# Usage: phase17_truth.sh start | stop | place [mission] | remove | here | nearest <from> [without ...] | move <name> <north> <east>
export GZ_IP=127.0.0.1 PYTHONNOUSERSITE=1
cd "$(dirname "$0")"
case "${1:-here}" in
  start) tmux kill-session -t =phase17_truth 2>/dev/null
         tmux new-session -d -s phase17_truth "python3 phase17_truth.py record > /tmp/phase17_truth.log 2>&1"
         sleep 2; [ -s /tmp/phase17_track ] || { echo "[phase17] no positions from Gazebo; see /tmp/phase17_truth.log" >&2; exit 1; } ;;
  stop) tmux kill-session -t =phase17_truth 2>/dev/null; exit 0 ;;
  *) exec timeout 60 python3 phase17_truth.py "$@" ;;
esac
