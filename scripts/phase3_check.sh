#!/bin/bash
# Phase 3 gate (run on the Mac): PX4 on drone-vm is linked to this Mac's backend,
# which takes the drone up to 5 m and lands it. Starts the simulation if it is not
# running, and stops it afterwards only if this script started it.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 drone-vm)
MAC_IP="${MAC_IP:-192.168.64.1}"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }

scripts/deploy.sh --apply >/dev/null || { echo "[phase3] FAIL: deploy"; exit 1; }
"${SSH[@]}" 'timeout 60 ~/IndependentDrone/simulation/phase4_build.sh --companion-only >/tmp/phase4_companion.log 2>&1' || { echo "[phase3] FAIL: companion build"; exit 1; }
STARTED=0
if ! "${SSH[@]}" 'tmux has-session -t =px4' 2>/dev/null; then
  "${SSH[@]}" 'cd ~/IndependentDrone && timeout 60 simulation/phase1_up.sh' || { echo "[phase3] FAIL: could not start the simulation"; exit 1; }
  STARTED=1
fi
cleanup() { [ "$STARTED" = 1 ] && "${SSH[@]}" 'cd ~/IndependentDrone && timeout 30 simulation/phase1_down.sh' >/dev/null; }
trap cleanup EXIT
"${SSH[@]}" "~/IndependentDrone/simulation/phase3_link.sh $MAC_IP" || { echo "[phase3] FAIL: PX4 link"; exit 1; }
sleep 3
cd backend && T 110 ../.venv/bin/python -m checks.drone
RC=$?
[ $RC = 0 ] && echo "[phase3] PASS" || { echo "[phase3] FAIL (rc=$RC)"; tail -n 15 /tmp/backend.log; }
exit $RC
