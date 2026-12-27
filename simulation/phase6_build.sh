#!/bin/bash
# Install aiortc (WebRTC for the video node) for this project only, in ~/drone_video_libs, a folder
# this script owns and replaces. Only the video node has it on its PYTHONPATH. Safe to run twice.
set -eo pipefail
source "$(dirname "$0")/phase1_env.sh"
# cryptography 51 brings OpenSSL 4.1, whose DTLS 1.3 aiortc 1.15 cannot speak: the video connection
# hangs at "connecting". Raise the two together, and only if test/test_video.py passes.
WANT=(aiortc==1.15.0 cryptography==50.0.2)
if [ "$(cat "$VIDEO_LIBS/.installed" 2>/dev/null)" = "${WANT[*]}" ]; then echo "[phase6] ${WANT[*]} already installed"; exit 0; fi
rm -rf "$VIDEO_LIBS"
PYTHONNOUSERSITE=1 python3 -m pip install -q --target "$VIDEO_LIBS" "${WANT[@]}"
PYTHONNOUSERSITE=1 PYTHONPATH="$VIDEO_LIBS" python3 -c 'import aiortc, av, cv2'
echo "${WANT[*]}" > "$VIDEO_LIBS/.installed"
echo "[phase6] Installed ${WANT[*]}"
