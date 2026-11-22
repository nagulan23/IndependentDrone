#!/bin/bash
# PX4 SITL + Gazebo Launch Script for Ubuntu 22.04 VM
# Run this script inside your Ubuntu VM terminal

set -e

# Configuration
PX4_DIR="${HOME}/PX4-Autopilot"
VEHICLE_TARGET="px4_sitl"
MODEL="gz_x500"

echo "=================================================="
echo " Starting PX4 SITL & Gazebo Simulation"
echo " Target Model: ${MODEL}"
echo " MAVSDK UDP Port: 14540"
echo " QGroundControl UDP Port: 14550"
echo "=================================================="

if [ ! -d "$PX4_DIR" ]; then
    echo "Error: PX4-Autopilot directory not found at ${PX4_DIR}."
    echo "Please clone PX4-Autopilot first: git clone https://github.com/PX4/PX4-Autopilot.git --recursive ${PX4_DIR}"
    exit 1
fi

cd "$PX4_DIR"

# Source ROS 2 if installed
if [ -f "/opt/ros/humble/setup.bash" ]; then
    source /opt/ros/humble/setup.bash
    echo "[Info] Sourced ROS 2 Humble environment."
fi

# Launch PX4 SITL with Gazebo
echo "[Info] Building and launching ${VEHICLE_TARGET} with ${MODEL}..."
if [ "$1" == "headless" ]; then
    echo "[Info] Launching Gazebo in headless mode (no GUI)."
    HEADLESS=1 make ${VEHICLE_TARGET} ${MODEL}
else
    echo "[Info] Launching Gazebo with GUI. If it crashes, try './launch_simulation.sh headless'."
    make ${VEHICLE_TARGET} ${MODEL}
fi
