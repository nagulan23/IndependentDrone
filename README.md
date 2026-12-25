# Drone Orchestration System Architecture & Requirements

## Overview
This repository contains the full codebase for the AI-Driven Cloud-to-Edge Drone Orchestration System.

## Project Structure
- `backend/`: Node.js server on the Mac. It is the MAVLink ground station for PX4, serves HTTP and WebSocket telemetry, and parses natural-language commands.
- `frontend/`: React dashboard (copied from the VM; not built yet).
- `ros2_ws/`: ROS 2 Humble workspace on `drone-vm`. `drone_companion` has the odometry node and the Phase 1 check; the tree measurement node is still a stub.
- `simulation/`: PX4 SITL and Gazebo launch and tmux scripts, run on `drone-vm`.
- `scripts/`: `deploy.sh` (Mac to `drone-vm` rsync, preview by default) and `phase3_check.sh`.
- `docs/`: architecture and setup notes.
- `CLAUDE.md`, `CONTRACT.md`, `docs/progress.md`: working rules, interfaces and phase status.

## Quick Start
Machines: the Mac runs the backend and frontend; `drone-vm` (Ubuntu 22.04, `ssh drone-vm`) runs PX4, Gazebo, the XRCE agent and ROS 2.

1. Sync the repo to the VM: `scripts/deploy.sh --apply`.
2. On the VM, start the simulation in tmux: `simulation/phase1_up.sh` (add `GUI=1` to see Gazebo).
3. Run the checks:
   - Odometry (Phase 1): `simulation/phase1_check.sh`
   - Takeoff and land (Phase 2): `simulation/phase2_check.sh`
   - Mac backend (Phase 3): `scripts/phase3_check.sh`, which also links PX4 to the Mac
4. Stop the simulation: `simulation/phase1_down.sh`.

Read `CLAUDE.md` before running anything on the VM. Long-running processes go in tmux, not the foreground.
