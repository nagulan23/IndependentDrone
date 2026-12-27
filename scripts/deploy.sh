#!/bin/bash
# Sync the repo from the Mac to drone-vm. Previews by default; --apply copies.
# Never deletes files on the VM. Skips backend/ and frontend/, which run on the Mac.
set -euo pipefail
cd "$(dirname "$0")/.."
MODE=(--dry-run)
case "${1:-}" in
  "") echo "[deploy] Preview only. Use --apply to copy." ;;
  --apply) MODE=() ;;
  *) echo "Usage: $0 [--apply]" >&2; exit 2 ;;
esac
rsync -rlptzci ${MODE[@]+"${MODE[@]}"} --timeout=30 \
  -e "ssh -o BatchMode=yes -o ConnectTimeout=10" \
  --exclude .git --exclude .DS_Store --exclude node_modules --exclude __pycache__ \
  --exclude /backend --exclude /frontend --exclude .venv --exclude .pytest_cache --exclude /package-lock.json --exclude /pyproject.toml --exclude /uv.lock --exclude /.python-version \
  --exclude '.env*' --exclude /ros2_ws/build --exclude /ros2_ws/install --exclude /ros2_ws/log \
  ./ "${DEPLOY_TARGET:-drone-vm:IndependentDrone/}"
