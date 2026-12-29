#!/bin/bash
# Phase 16 gate (run on the Mac, about 2 minutes; nothing flies and the VM is not needed): missions in words on the real
# page, in Google Chrome, with the real model and a made-up drone in a small drawn world. The drone finds three cars and
# asks which one with numbered pictures; a new command in place of an answer is flown from where the drone is; a question
# nobody answers times out and the drone comes home; every number of the report is in the record; an obstacle leads to a
# new program; Stop acts while the model is thinking. Needs Ollama with the model. AGENT_MODEL=<name> tries another one.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase16] FAIL: $1"; exit 1; }
MODEL="${AGENT_MODEL:-$(.venv/bin/python -c 'from agent.model import agent_model; print(agent_model())')}"
ollama show "$MODEL" >/dev/null 2>&1 || fail "no model $MODEL; get it with: ollama pull $MODEL"
[ -d frontend/node_modules ] || (cd frontend && T 180 npm ci >/tmp/phase16_npm.log 2>&1) || fail "npm ci in frontend/ (/tmp/phase16_npm.log)"
(cd frontend && T 30 npm test >/tmp/phase16_page.log 2>&1 && T 60 npm run build >>/tmp/phase16_page.log 2>&1) || fail "the page's tests or build (/tmp/phase16_page.log)"
T 120 .venv/bin/python -m pytest -q >/tmp/phase16_unit.log 2>&1 || fail "unit tests (/tmp/phase16_unit.log)"
(cd frontend && T 560 node test_agent.js) || fail "see above"
echo "[phase16] PASS"
