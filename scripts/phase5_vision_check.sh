#!/bin/bash
# Phase 5 gate, part 1 (Mac only, nothing flies): the real models in Ollama answer questions
# about saved photos and turn sentences into plans.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase5] FAIL: $1"; exit 1; }
curl -sf -m 5 "${OLLAMA_HOST:-http://localhost:11434}/api/version" >/dev/null || fail "Ollama is not running on this Mac"
T 300 .venv/bin/python -m pytest -q >/tmp/phase5_unit.log 2>&1 || fail "backend unit tests (/tmp/phase5_unit.log)"
cd backend
T 300 ../.venv/bin/python -m checks.vision || fail "photo questions"
T 300 ../.venv/bin/python -m checks.planner --min 0.9 "${OLLAMA_MODEL:-qwen2.5-coder:7b}" || fail "planning"
echo "[phase5] PASS"
