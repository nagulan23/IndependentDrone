# System Architecture & UTM/Parallels VM Setup Guide

## 1. Environment Architecture

```
+-----------------------------------------------------------------------------------+
|                            HOST (M3 Mac / macOS)                                  |
|                                                                                   |
|  +------------------------------+       +--------------------------------------+  |
|  | React Frontend Dashboard     |       | Node.js Cloud Backend (The Brain)    |  |
|  | - Port 3000                  |       | - Port 4000 (HTTP/WS)               |  |
|  | - Commands, video, results   |       | - MAVLink ground station (UDP 14550)|  |
|  +--------------+---------------+       +------------------+-------------------+  |
|                 ^                                          |                      |
|                 | WebSockets / WebRTC                      | MAVLink (UDP), HTTP  |
+-----------------|------------------------------------------|----------------------+
                  |                                          |
                  +-------------------+  +-------------------+
                                      |  | (Shared / Bridged Network)
                                      v  v
+-----------------------------------------------------------------------------------+
|                  UTM / PARALLELS GUEST VM (Ubuntu 22.04 LTS)                      |
|                                                                                   |
|  +-------------------------------------+   +-----------------------------------+  |
|  | PX4 SITL Flight Controller          |   | ROS 2 Companion Computer Logic    |  |
|  | - MAVLink to the Mac (UDP 14550)    |   | - Micro-XRCE-DDS Agent            |  |
|  | - Gazebo, headless or with a window |<=>| - OpenCV vision, search, guard     |  |
|  | - Camera and gimbal drone (x500)   |   | - Gazebo ROS Camera Bridge        |  |
|  +-------------------------------------+   +-----------------------------------+  |
+-----------------------------------------------------------------------------------+
```

### How a task runs
The user gives a task in plain language. The Mac backend plans it with a language model as a short list of general steps (take off, search an area, hover over the red car, measure a tree, land). The drone runs the steps it can run alone and reports events and a few chosen pictures, not video. The Mac and the operator make the judgement calls. Nothing is specific to one task: "find the white van" and "find the red car" use the same search.

| On the drone (fast, safe, works when the link drops) | On the Mac (judgement, language, memory) |
| :-- | :-- |
| Obstacle avoidance and stopping | Understanding the request, planning, choosing steps |
| Sweeping an area; holding a position or offset | Deciding which candidate is the right one |
| A cheap detector with a parameter (colour, marker, or anything that stands out from the ground) | Open-vocabulary recognition ("white van", "open door") on candidate pictures |
| Safety limits: speed, altitude, geofence, return on link loss (beyond PX4's own failsafes, this project builds only the obstacle stop) | Replanning when something is found, lost or blocked |
| Sending events and a few good pictures | Showing pictures to the operator |

Plans are data, not code: a sequence of steps, later with handlers for events (found, lost, finished, blocked). No scripts are sent to the drone, and safety limits are never part of a plan. Steps fall into three kinds: perceive (a detector with a target parameter), act on a target (keep it in view, hold an offset, hover over it), and move without a target (go to, sweep, hold, return). The drone sends candidates (a few pictures with positions and counts), the Mac confirms or rejects them, and a person confirms before the drone flies to one.

### Design decisions
| Topic | Decision | Why |
| :-- | :-- | :-- |
| Models | Ollama on the Mac: `qwen2.5-coder:7b` plans, `qwen3-vl:8b-instruct` looks at pictures | Free per call and the pictures stay on the Mac. The vision model planned 14 of 18 test sentences right against 18 of 18 for the coder, so it does not plan |
| Fallback | The rule-based parser runs only when no model can be reached; a plan the models make but cannot make safe (unknown step, missing number) is refused whole | Flying half a plan is worse than not flying |
| Ranking | By the likelihood the vision model gives to yes, in three bands (`likely`, `possible`, `unlikely`) | The model is cautious about simple shapes, but a wrong description scores near zero. A number the model writes about itself means little |
| What the drone detects | `any`: whatever stands out from the ground's colour, when the target has no colour the drone knows | A colour filter would hide the wrong answers from the vision model |
| What the model sees | A clean crop around the candidate, from the sighting that shows it from about 45 degrees | Several things can be in one frame, and a van from straight above is only a white rectangle |
| Test objects | Boxes, cylinders and ellipsoids built by script (`simulation/phase5_objects.sh`) | No downloads or licences, and the simulated lidar sees only those shapes |
| Cameras in the VM | Ogre 1 on the VM desktop, not Ogre 2 | Ogre 2 hangs headless and used 8.5 GB; this is also why the lidar is computed, not rendered |
| Live video | WebRTC with aiortc, straight from a node on the drone's computer to the browser; the backend only passes on the set-up messages | `Documents/` asks for WebRTC. Sending the video through Node.js would add a second encoder on the Mac, which has no memory to spare |
| Stopping | Stop, Land and Return end the mission in the backend and the sweep on the drone, and are never refused | A sweep is flown by the drone itself and would send its next waypoint over a landing |
| Dashboard | Shows only what the backend sent, and a dash when there is nothing; a candidate is flown to only when a person presses its button | A number that looks live but is not is worse than none |
| Companion commands | Published on `/fmu/in/vehicle_command_v1` | The unversioned topic silently goes nowhere |

## 2. Complete Step-by-Step UTM VM Setup Guide (M3 Mac / Apple Silicon)

If you do not have an Ubuntu VM setup yet, follow this complete step-by-step guide to install **UTM** (Free, Open-Source Virtualization for macOS) and **Ubuntu 22.04 LTS (ARM64)** on your M3 Mac.

---

### Step 1: Download Required Software on Mac

1. **Download & Install UTM for macOS**:
   - Download directly from [https://mac.utm.app](https://mac.utm.app) or run in Mac Terminal:
     ```bash
     brew install --cask utm
     ```
2. **Download Ubuntu 22.04.5 LTS Live Server ARM64 ISO** (for Apple Silicon):
   - Download from the official Ubuntu release server:
     [https://cdimage.ubuntu.com/releases/jammy/release/ubuntu-22.04.5-live-server-arm64.iso](https://cdimage.ubuntu.com/releases/jammy/release/ubuntu-22.04.5-live-server-arm64.iso)

---

### Step 2: Create the Virtual Machine in UTM

1. Open **UTM** on your Mac.
2. Click **"+" (Create a New Virtual Machine)**.
3. Select **Virtualize** *(Do NOT choose Emulate – Virtualize runs natively at maximum speed on Apple Silicon)*.
4. Choose **Linux**.
5. Click **Browse** under *Boot ISO Image* and select your downloaded `ubuntu-22.04...arm64.iso` file.
6. **Hardware Configuration**:
   - **RAM**: Set to **8192 MB** (8 GB) or **10240 MB** (10 GB).
   - **CPU Cores**: Set to **4** or **6** cores.
7. **Storage Configuration**:
   - Set Drive Size to **64 GB** *(PX4, Gazebo, and ROS 2 require ~25 GB after compilation)*.
8. **Display & Graphics Settings**:
   - Ensure **VirtIO GPU (GL supported)** or **3D Acceleration** is checked under Display Settings *(required for Gazebo 3D rendering)*.
9. Name the VM (e.g. `Ubuntu 22.04 ROS2 PX4`) and click **Save**.

---

### Step 3: Install Ubuntu OS inside the VM

1. In UTM, select your new VM and click the **Play (Start)** button.
2. In the GRUB boot menu, select **Try or Install Ubuntu**.
3. Complete the Ubuntu graphical installation wizard:
   - Language: **English**.
   - Keyboard Layout: **English (US)**.
   - Installation Type: **Normal Installation** (Download updates while installing).
   - Create your user account:
     - **Name**: `Drone Dev`
     - **Username**: `droneuser`
     - **Password**: `dronepass` (or your preferred password).
4. When installation finishes, click **Restart Now**.
5. **Eject ISO Image**: In UTM top menu bar, click CD icon -> **Clear**, then press Enter in the VM window to boot into your new Ubuntu Desktop.

---
---

### Step 3.5: Install Ubuntu Desktop Environment (Required for Gazebo GUI)

After installing Ubuntu Server and rebooting, log in to your server VM. Then, open a terminal and install the `ubuntu-desktop` package:

```bash
sudo apt update
sudo apt install -y ubuntu-desktop
sudo reboot
```

*This will install the full GNOME desktop environment, which is required for running Gazebo's 3D graphical user interface. After the reboot, your VM will boot into the graphical desktop.*

---
---

### Step 4.5: Clone the Project Repository (IndependentDrone)

Once your Ubuntu Desktop is installed and you've logged in, open a terminal (`Ctrl` + `Alt` + `T`) and clone the project repository. This will bring all the code (backend, frontend, simulation, ROS 2 workspace) into your VM.

1.  **Install Git** (if not already installed):
    ```bash
    sudo apt update
    sudo apt install -y git
    ```
2.  **Clone the repository**:
    Navigate to your home directory and clone your `IndependentDrone` GitHub repository. **Replace `<YOUR_REPO_URL>` with the HTTPS URL of your own forked repository.**
    ```bash
    cd ~
    git clone <YOUR_REPO_URL>
    ```
    *Example: `git clone https://github.YourGitHubUsername/IndependentDrone.git`*

---

### Step 4: Install SPICE Guest Tools (Shared Clipboard & Resolution)

Once inside your new Ubuntu desktop, open a terminal (`Ctrl` + `Alt` + `T`) and run:

```bash
sudo apt update
sudo apt install -y spice-vdagent spice-webdavd
sudo reboot
```

*This enables copy/paste clipboard sharing between your Mac and the VM, as well as automatic 3D screen resizing.*

---

### Step 5: Install ROS 2 Humble, PX4 Autopilot & Gazebo inside VM

Inside the VM terminal (`Ctrl` + `Alt` + `T`), copy and paste the following automated setup script:

```bash
# 1. Update system dependencies
sudo apt update && sudo apt upgrade -y
sudo apt install -y git build-essential cmake python3-pip curl wget software-properties-common

# 2. Add ROS 2 Humble repository
sudo add-apt-repository universe -y
sudo curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key -o /usr/share/keyrings/ros-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu $(. /etc/os-release && echo $UBUNTU_CODENAME) main" | sudo tee /etc/apt/sources.list.d/ros2.list > /dev/null

# 3. Install ROS 2 Humble Desktop & tools
sudo apt update
sudo apt install -y ros-humble-desktop ros-dev-tools python3-colcon-common-extensions python3-rosdep
sudo rosdep init && rosdep update

# 4. Clone and setup PX4 Autopilot with Gazebo
git clone https://github.com/PX4/PX4-Autopilot.git --recursive ~/PX4-Autopilot
cd ~/PX4-Autopilot
bash ./Tools/setup/ubuntu.sh --no-sim-tools
bash ./Tools/setup/ubuntu.sh

# 5. Build Micro-XRCE-DDS Agent (PX4 <-> ROS 2 Bridge)
git clone https://github.com/eProsima/Micro-XRCE-DDS-Agent.git ~/Micro-XRCE-DDS-Agent
cd ~/Micro-XRCE-DDS-Agent
mkdir build && cd build
cmake ..
make -j$(nproc)
sudo make install
sudo ldconfig

# 6. Add ROS 2 sourcing to bashrc
echo "source /opt/ros/humble/setup.bash" >> ~/.bashrc
source ~/.bashrc

echo "=================================================="
echo " SETUP COMPLETE! Reboot your VM now: sudo reboot"
echo "=================================================="
```

---

### Step 6: Test Simulation & MAVLink Connectivity

After running `sudo reboot` and successfully cloning the `IndependentDrone` repository into your VM:

1.  **Open a terminal inside your VM.**
2.  **Navigate to your project directory (where you cloned `IndependentDrone`):**
    ```bash
    cd ~/IndependentDrone
    ```
3.  **Launch PX4 SITL with Gazebo in HEADLESS MODE (Recommended for VMs):**
    This will run the simulation in the background without a graphical window, bypassing common VM graphics issues.
    ```bash
    ./simulation/launch_simulation.sh headless
    ```

    *   **Expected Terminal Output:** You should see `[Info] Launching Gazebo in headless mode (no GUI).` followed by PX4 startup messages, and eventually the `pxh>` prompt.
    *   **Crucially, no Gazebo 3D window should appear.**

4.  **In the `pxh>` prompt, test autonomous flight commands:**
    ```bash
    pxh> commander takeoff
    # Wait a few seconds
    pxh> status
    # Observe altitude in status output
    pxh> commander land
    ```

    *   **Verification:** You will see `INFO` messages in the terminal indicating the drone's arming, takeoff, and landing actions. The `pxh> status` command will show updated flight mode and altitude, confirming the simulation is running correctly even without the GUI.

---

### Step 7: Edge Companion Computer Setup (ROS 2 & Micro-XRCE-DDS)

The Companion Computer inside the VM listens to PX4 uORB topics via Micro-XRCE-DDS and executes computer vision algorithms (e.g., OpenCV tree height estimation).

1. **Launch the Micro-XRCE-DDS Agent inside Ubuntu VM:**
   ```bash
   MicroXRCEAgent udp4 -p 8888
   ```
   *(This bridges PX4 internal topics directly into ROS 2 `/fmu/out/...` topics).*

2. **Build and Source the ROS 2 Companion Workspace:**
   ```bash
   cd ~/IndependentDrone/ros2_ws
   colcon build
   source install/setup.bash
   ```

3. **Run the Edge Tree Measurement Vision Node:**
   ```bash
   ros2 run drone_companion tree_measurement_node
   ```

---

### Step 8: Cloud AI Dispatcher Setup (Ollama + Function Calling)

1. **Ensure Ollama is running on your Mac Host, with the planning and the vision model:**
   ```bash
   ollama pull qwen2.5-coder:7b
   ollama pull qwen3-vl:8b-instruct
   ```

2. **Start the Cloud Orchestration Backend on your Mac Host:**
   ```bash
   cd /Users/nags/Documents/GitHub/IndependentDrone/backend
   npm install
   VM_IP=<YOUR_VM_IP> npm run dev
   ```

3. **Test Natural Language Drone Dispatch via REST API:**
   ```bash
   curl -X POST http://localhost:4000/api/ai/dispatch \
     -H "Content-Type: application/json" \
     -d '{"prompt": "Take off to 10 meters and measure the tree height"}'
   ```


### Step 9: Dashboard

1. **On the VM, once:** install the live video library (about 130 MB in `~/drone_video_libs`, no `sudo`):
   ```bash
   simulation/phase6_build.sh
   ```
2. **On the Mac, with the backend from Step 8 running:**
   ```bash
   cd /Users/nags/Documents/GitHub/IndependentDrone/frontend
   npm install
   npm run dev
   ```
3. Open http://localhost:3000. Live video needs the camera simulation (`CAMERA=1`). If macOS asks whether the browser may find devices on the local network, allow it: the video comes straight from the VM. To change it later: System Settings, Privacy & Security, Local Network.

---

## 3. Host-to-VM Networking & Communication Matrix

### Identifying VM IP Address:
Inside Ubuntu VM terminal:
```bash
ip a | grep inet
```
*Take note of the VM IP (e.g. `192.168.64.x`). In this project the VM pushes MAVLink to the Mac: run `simulation/phase3_link.sh <mac-ip>` on the VM, and the backend listens on UDP 14550.*

### Network Ports Reference
All ports, hosts and what each carries are in `CONTRACT.md`.

---

## 4. Environment Facts
- **Machines:** the Mac (M3, 16 GB, about 217 GB free) runs the backend, the frontend and Ollama; edit there and run `scripts/deploy.sh --apply`. `drone-vm` (192.168.64.3, user `droneuser`, Ubuntu 22.04 ARM64, 6 cores, about 10 GB RAM, no GPU for compute, no PyTorch or ONNX) runs PX4, Gazebo and ROS 2. Its root volume was grown from 30 GB to 60 GB on 2026-12-26 (30 GB free).
- **Rules for working on both:** `CLAUDE.md`.
- **Gazebo cameras** need `CAMERA=1` and the VM desktop logged in; see the design decisions above.
- **Not yet done and known problems:** `docs/progress.md`, Open items.
