#!/bin/bash
# Point a PX4 MAVLink ground-station link at the Mac. Safe to run twice.
# Usage: phase3_link.sh [mac_ip]   (default 192.168.64.1)
MAC_IP="${1:-192.168.64.1}"
BIN="${HOME}/PX4-Autopilot/build/px4_sitl_default/bin"
for _ in $(seq 1 30); do
  [ -S /tmp/px4-sock-0 ] && "$BIN/px4-commander" status >/dev/null 2>&1 && break
  sleep 1
done
[ -S /tmp/px4-sock-0 ] || { echo "[phase3] PX4 is not running" >&2; exit 1; }
linked() { ss -lnu | grep -q ':14591 '; }
if linked; then echo "[phase3] Already linked"; exit 0; fi
# The default (normal) mode sends the standard ground-station telemetry; the Mac's
# heartbeat also satisfies PX4's "connection to the GCS" arming check.
"$BIN/px4-mavlink" start -u 14591 -o 14550 -t "$MAC_IP" -r 4000000 -f
sleep 1
linked || { echo "[phase3] Link did not start; see /tmp/px4.log" >&2; exit 1; }
echo "[phase3] PX4 now sends MAVLink to $MAC_IP:14550"
