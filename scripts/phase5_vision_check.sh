#!/bin/bash
# Phase 5 gate, part 1 (Mac only, nothing flies): the real models in Ollama answer questions
# about saved photos and turn sentences into plans.
set -u
cd "$(dirname "$0")/../backend"
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase5] FAIL: $1"; exit 1; }
curl -sf -m 5 "${OLLAMA_HOST:-http://localhost:11434}/api/version" >/dev/null || fail "Ollama is not running on this Mac"
T 60 npm test >/tmp/phase5_unit.log 2>&1 || fail "backend unit tests (/tmp/phase5_unit.log)"
T 300 node src/test_vision.js || fail "photo questions"
T 300 node src/eval_planner.js --min 0.9 "${OLLAMA_MODEL:-qwen2.5-coder:7b}" || fail "planning"
echo "[phase5] PASS"
