# Drone Orchestration System Architecture & Requirements

## Overview
This repository contains the full codebase for the AI-Driven Cloud-to-Edge Drone Orchestration System.

## Project Structure
- `backend/`: Python server on the Mac (the gateway). It is the MAVLink ground station for PX4, serves HTTP and WebSocket telemetry, plans natural-language commands with a local language model, and asks a local vision model about pictures (both through Ollama).
- `contracts/`: the types the pieces talk through (`CONTRACT.md` as code), their JSON schemas, and a fake of each piece of the agent layer.
- `frontend/`: React dashboard: typed commands, live video and telemetry, the pictures a search found with the vision model's ranking, and Stop, Land and Return.
- `ros2_ws/`: ROS 2 Humble workspace on `drone-vm`. `drone_companion` has the odometry node, the flight checks and the vision nodes that measure a tree and find the landing pad, the safety supervisor, and the drone service that flies and takes photos with depth for the Mac.
- `simulation/`: PX4 SITL and Gazebo launch and tmux scripts, run on `drone-vm`.
- `scripts/`: `deploy.sh` (Mac to `drone-vm` rsync, preview by default) and the `phase*_check.sh` self-checks.
- `Documents/`: the original design and stack. Not redesigned.
- `docs/ARCHITECTURE_AND_SETUP.md`: how the system is split between the drone and the Mac, the design decisions, and how to set up the VM and the Mac.
- `docs/progress.md`: every phase (done and pending), the open items and the dated log of check results.
- `CONTRACT.md`: ports, schemas and endpoints. `CLAUDE.md`: working rules and commands.

## Quick Start
Machines: the Mac runs the backend and frontend; `drone-vm` (Ubuntu 22.04, `ssh drone-vm`) runs PX4, Gazebo, the XRCE agent and ROS 2.

0. On the Mac, once: `brew install uv`, then `uv sync` in the repo root.
1. Sync the repo to the VM: `scripts/deploy.sh --apply`.
2. On the VM, start the simulation in tmux: `simulation/phase1_up.sh` (add `GUI=1` to see Gazebo).
3. Run the checks:
   - Odometry (Phase 1): `simulation/phase1_check.sh`
   - Takeoff and land (Phase 2): `simulation/phase2_check.sh`
   - Mac backend (Phase 3): `scripts/phase3_check.sh`, which also links PX4 to the Mac
   - Camera, tree measurement and pad landing (Phase 4): `scripts/phase4_check.sh`, after running `simulation/phase4_build.sh` once on the VM
   - Gimbal camera finds a red car, hovers over it and follows it (Phase 4): `scripts/phase4_gimbal_check.sh`
   - The drone stops itself short of a wall (obstacle guard): `scripts/phase4_obstacle_check.sh`
   - Commands that ignore every limit cause no breach (Phase 12, on the VM): `simulation/phase12_check.sh`
   - The drone sweeps an area for a colour and hovers over the candidate you confirm: `scripts/phase4_search_check.sh`
   - The vision and language models on the Mac (Phase 5, nothing flies): `scripts/phase5_vision_check.sh`, after `ollama pull qwen2.5-coder:7b` and `ollama pull qwen3-vl:8b-instruct`
   - One typed command finds the white van and ranks it ahead of a red car (Phase 5): `scripts/phase5_search_check.sh`
   - The dashboard in a real browser, from a typed command to the landing (Phase 6): `scripts/phase6_check.sh`
   - Things named in words are found, placed and judged from photos with depth, traps included (Phase 14): `scripts/phase14_check.sh`, after `ollama pull qwen3.5:4b`
   - The model's programs are stopped at their limits and do what 20 sentences ask, on a stand-in drone (Phase 15, nothing flies): `scripts/phase15_check.sh`
4. To use the dashboard, start the simulation with `CAMERA=1`, link it with `simulation/phase3_link.sh`, then run `uv run gateway` in `backend/` and `npm run dev` in `frontend/` and open http://localhost:3000. First time: Step 9 in `docs/ARCHITECTURE_AND_SETUP.md`.
5. Stop the simulation: `simulation/phase1_down.sh`.

Read `CLAUDE.md` before running anything on the VM. Long-running processes go in tmux, not the foreground.
