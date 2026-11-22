# Drone Orchestration System Architecture & Requirements

## Overview
This repository contains the full codebase for the AI-Driven Cloud-to-Edge Drone Orchestration System.

## Project Structure
- `backend/`: Node.js backend server handling LLM tool dispatching, MAVSDK flight commands, and WebSocket telemetry stream.
- `frontend/`: React dashboard for human natural language input, live telemetry display, and WebRTC video feed.
- `ros2_ws/`: ROS 2 Humble workspace for companion computer perception nodes (OpenCV object height measurement).
- `simulation/`: PX4 SITL and Gazebo world/vehicle model definitions.
- `docs/`: Architecture diagrams, VM installation steps, and API specifications.

## Quick Start
1. Read `docs/ARCHITECTURE_AND_SETUP.md` for environment setup in UTM / Parallels VM.
2. Initialize backend: `cd backend && npm install`.
3. Launch PX4 SITL & Micro-XRCE-DDS agent inside Ubuntu 22.04 VM.
