#!/bin/bash
# Phase 15 gate (run on the Mac, about 10 minutes; nothing flies and the VM is not needed): programs that misbehave are
# stopped inside their limits, a saved program goes on in another process, and the model writes programs for the 20
# sentences of checks/planner_cases.py. At least 19 must pass the type check and every rehearsal and do what was asked.
# Then 16 other sentences, for information only. Prints seconds per call and swap used.
# Needs Ollama with the model. AGENT_MODEL=<name> tries another one.
set -u
cd "$(dirname "$0")/.."
uv sync --frozen --quiet || { echo "FAIL: uv sync (the Python environment)"; exit 1; }
T() { perl -e 'alarm shift; exec @ARGV' "$@"; }
fail() { echo "[phase15] FAIL: $1"; exit 1; }
MODEL="${AGENT_MODEL:-$(.venv/bin/python -c 'from agent.model import agent_model; print(agent_model())')}"
ollama show "$MODEL" >/dev/null 2>&1 || fail "no model $MODEL; get it with: ollama pull $MODEL"
(T 120 .venv/bin/python -m pytest -q >/tmp/phase15_unit.log 2>&1) & UNIT=$!
cd backend
T 60 ../.venv/bin/python -m checks.hostile_programs || fail "a program got past its limits"
wait "$UNIT" || fail "unit tests (/tmp/phase15_unit.log)"
T 1500 caffeinate -i ../.venv/bin/python -m checks.programs --min 19 --save "${PROGRAMS:-/tmp/phase15_programs}" "$MODEL" || fail "fewer than 19 of 20 programs are right"
echo "[phase15] For information, other sentences (only being fit to fly is scored):"
T 1200 caffeinate -i ../.venv/bin/python -m checks.programs --others --save "${PROGRAMS:-/tmp/phase15_programs}" "$MODEL"
echo "[phase15] PASS"
