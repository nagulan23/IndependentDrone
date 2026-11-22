# Phase 2: PX4 SITL & Gazebo Simulation Setup Guide

This guide provides detailed instructions to set up, launch, and test the PX4 SITL (Software-In-The-Loop) flight stack and Gazebo 3D simulator inside your **Ubuntu 22.04 LTS VM (UTM / Parallels)** on Apple Silicon.

---

## 1. Prerequisites Installation (Inside Ubuntu 22.04 VM)

Open a terminal inside your Ubuntu 22.04 VM and execute:

```bash
# Update Ubuntu system packages
sudo apt update && sudo apt upgrade -y
sudo apt install -y git build-essential cmake python3-pip curl wget

# Clone PX4 Autopilot repository (recursive for submodules)
git clone https://github.com/PX4/PX4-Autopilot.git --recursive ~/PX4-Autopilot

# Run PX4 official setup script for Ubuntu
cd ~/PX4-Autopilot
bash ./Tools/setup/ubuntu.sh

# Reboot VM to apply permissions and setup
sudo reboot
```

---

## 2. Launching PX4 SITL + Gazebo Simulator

After rebooting the VM, open a terminal. Due to potential graphics acceleration issues in VMs on Apple Silicon, it is recommended to run Gazebo in **headless mode** (without the graphical user interface).

### Option A: Headless Mode (Recommended for VMs)

Run the following command in your VM terminal:

```bash
cd ~/PX4-Autopilot
./simulation/launch_simulation.sh headless
```

*   **Expected Output:** The terminal will show PX4 SITL starting, and you will get the `pxh>` prompt. **No Gazebo 3D window will appear.**

### Option B: With GUI (If your VM graphics support it)

If you wish to attempt running with the Gazebo GUI (may crash):

```bash
cd ~/PX4-Autopilot
./simulation/launch_simulation.sh
```

*   **Expected Output:** A Gazebo 3D GUI window *should* open, rendering an **x500 quadcopter**. The terminal displays the `pxh>` (PX4 Shell prompt).

---

## 3. Testing Autonomous Flight in PX4 Shell

Once the `pxh>` prompt appears in the terminal (after either headless or GUI launch):

```bash
# Takeoff command (Vehicle will arm motors and climb to ~2.5m altitude)
pxh> commander takeoff

# Check vehicle status
pxh> status

# Land command
pxh> commander land
```

*   **Verification (Headless Mode):** The terminal output will show log messages indicating the drone's actions (e.g., `INFO [commander] ... takeoff`). Pay attention to the altitude reported in telemetry if subscribed, or use `pxh> status` to check flight mode. The lack of crash and continued `pxh>` prompt indicates success.
*   **Verification (GUI Mode):** Observe the quadcopter spinning its propellers, taking off, hovering, and landing upon command in the Gazebo 3D GUI.

---

## 4. Host-to-VM MAVLink Networking Configuration

PX4 SITL broadcasts MAVLink telemetry across the following default UDP ports:

- **UDP 14540**: Primary offboard MAVSDK API endpoint (Node.js Cloud Backend).
- **UDP 14550**: Ground Control Station endpoint (QGroundControl).
- **UDP 14580**: Offboard companion computer connection.

### Enabling Host Access (Node.js Backend on Mac Host):
If your Node.js backend runs on your host Mac while PX4 SITL runs inside UTM/Parallels VM:

1.  Determine your VM IP address (inside Ubuntu VM terminal):
    ```bash
    ip a | grep inet
    ```
2.  Configure PX4 SITL to forward MAVLink UDP packets to your host Mac IP or broadcast address.
    *(By default in Shared Network mode, MAVLink UDP port 14540 is open on `0.0.0.0:14540` or localhost).*

---

## 5. Verification Checklist

- [ ] PX4 SITL compiles and starts without error.
- [ ] **(Headless Mode)** The `pxh>` prompt appears, and `commander takeoff` executes successfully (verified by terminal output).
- [ ] **(GUI Mode - Optional)** Gazebo 3D GUI opens and renders the x500 drone model, and drone responds to commands.
- [ ] UDP Port 14540 is listening for MAVSDK backend connections.
