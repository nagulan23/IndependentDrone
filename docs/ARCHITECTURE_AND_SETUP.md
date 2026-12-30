# System Architecture & UTM/Parallels VM Setup Guide

## 1. Environment Architecture

```
+-----------------------------------------------------------------------------------+
|                            HOST (M3 Mac / macOS)                                  |
|                                                                                   |
|  +------------------------------+       +--------------------------------------+  |
|  | React Frontend Dashboard     |       | Python Cloud Backend (The Brain)     |  |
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
|  | - Gazebo, headless or with a window |<=>| - OpenCV vision, search, safety    |  |
|  | - Camera and gimbal drone (x500)   |   | - Gazebo ROS Camera Bridge        |  |
|  +-------------------------------------+   +-----------------------------------+  |
+-----------------------------------------------------------------------------------+
```

### How a task runs
The flow below is what runs today. The agent design in section 5 replaces its plan format (a list of steps becomes a short program with checkpoints) and adds a question flow; its safety supervisor is running; `docs/progress.md` phases 10 to 17 build it.

The user gives a task in plain language. The Mac backend plans it with a language model as a short list of general steps (take off, search an area, hover over the red car, measure a tree, land). The drone runs the steps it can run alone and reports events and a few chosen pictures, not video. The Mac and the operator make the judgement calls. Nothing is specific to one task: "find the white van" and "find the red car" use the same search.

| On the drone (fast, safe, works when the link drops) | On the Mac (judgement, language, memory) |
| :-- | :-- |
| Obstacle avoidance and stopping | Understanding the request, planning, choosing steps |
| Sweeping an area; holding a position or offset | Deciding which candidate is the right one |
| A cheap detector with a parameter (colour, marker, or anything that stands out from the ground) | Open-vocabulary recognition ("white van", "open door") on candidate pictures |
| Safety limits: height, distance, geofence, speed, obstacles, battery, return on link loss (the safety supervisor, section 5.6) | Replanning when something is found, lost or blocked |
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
| Test objects | Boxes, cylinders and ellipsoids built by script (`simulation/phase5_objects.sh`) | No downloads or licences. Each part also gets a collision shape, because the lidar sees nothing else |
| Cameras in the VM | Ogre 1 on the VM desktop, not Ogre 2, for pictures and depth | Ogre 2 draws nothing here: headless it took 1.7 GB in 16 s without one picture (8.5 GB when nothing stopped it), on the desktop it ends with `GLXBadFBConfig`. Ogre 1 gives depth right to 1 cm, once `simulation/depth_clip.cc` corrects the near clip that Gazebo gets wrong |
| Lidar in the VM | Gazebo's CPU lidar, which asks the physics engine | It sees meshes and needs no renderer. Ogre 1's lidar gives 0.1 or 30 m everywhere on the VM's graphics; with software drawing it is right, but slower (8.9 of 10 a second, 4 times the processor time) |
| Live video | WebRTC with aiortc, straight from a node on the drone's computer to the browser; the backend only passes on the set-up messages | `Documents/` asks for WebRTC. Sending the video through the backend would add a second encoder on the Mac, which has no memory to spare |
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
   brew install uv
   cd /Users/nags/Documents/GitHub/IndependentDrone
   uv sync
   cd backend && uv run gateway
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

---

## 5. Agent design

Agreed on 2026-12-26. This is the layer that turns a typed sentence into a mission. Sections 1 to 4 describe what runs today; phases 10 to 17 in `docs/progress.md` build this section, and until they pass, the code follows the flow in section 1. Interfaces are in `CONTRACT.md`, "Agent layer". Reasoning, sources and the walk-through of the three test requests: [Drone agent: clean-sheet design](https://claude.ai/artifact/GXxfRZYSCLAkQb238FZYi3).

### 5.1 Goals and non-goals
- **Goals:** the three requests ("check if there are any ripe coconuts in the coconut tree", "I missed a RC car in the lawn, can you find it", "can you find an opening into this building") and others like them run on one set of skills with no per-task code. The drone changes its plan when the world disagrees, asks the user when only the user can decide, and ends with a plain-words report with pictures. Height, distance, speed, battery, obstacle and geofence limits hold whatever the model writes. It costs nothing to run (local models, free software, 16 GB Mac).
- **Non-goals:** a real drone (keeping flight code portable is a nice-to-have), flying indoors, touching or carrying things, following moving targets, several drones, real-time control by the model (it decides about once a minute; code flies in between), keeping pictures private as an aim in itself.
- **Failure even if it works:** a confident wrong answer, or a skill that exists only for coconuts, cars or buildings.
- **No map.** The drone starts with the geofence and nothing else and finds the tree, lawn or building by looking.

### 5.2 Layers and where each runs
| Layer | Runs on | Job |
| :-- | :-- | :-- |
| Chat | Mac, the existing dashboard | The request, answers, questions with numbered pictures, the report; `stop` and `come home` act at once without the model |
| Mission manager | Mac | Plan, run, redecide, report; holds the mission record and counts every budget. It flies nothing itself: the program takes off, chooses the heights, comes home and lands. Only when a mission fails or uses up a budget in the air does it bring the drone home |
| Model | Mac, Ollama | One local model for writing programs, finding and judging in photos, and writing the report (three calls: `decide`, `see`, `write`) |
| Sandbox | Mac, own process | Runs the program; no files, no network, only skills |
| Skill runtime | Mac | Turns each skill call into flight, camera, model or chat work; places sightings on the local map; stops the program at an event |
| Drone service | VM | Fly to a point, aim, take a photo; matches picture, depth and position by time |
| Safety supervisor | VM, own process, 20 Hz | The drone service's only link to the flight controller; watches every movement against the limits, whoever commands it |
| Flight controller | VM, PX4 | Stabilises and flies; backstop fence, battery and lost-link actions |
| Simulator | VM, Gazebo | World, physics, gimbal camera, depth camera, lidar; knows the true answer, which only the test scorer reads |

Mac to VM is HTTP and JSON, photos as JPEG. If the Mac goes silent the supervisor hovers for 5 s, then flies home. If the supervisor dies, its setpoint stream stops and PX4 leaves Offboard mode into its own failsafe. Positions are metres north and east of the takeoff point and height above it; the model never sees latitude or longitude. The clock keeps running while the model thinks, so hovering costs battery.

**Language: Python for everything new.** The agent layer, the supervisor, the drone service and the scorer are written in Python; the browser pages stay React. Reasons: Monty (the sandbox) and its type checker are Python, so the skill API is written once as typed Python and is both what the program is checked against and what the runtime implements; ROS 2 Humble, MAVSDK (installable here as an aarch64 wheel), OpenCV, numpy, the Ollama client, the Blender and Gazebo scripts and the scoring all need Python anyway, so a Node mission manager would need a Python bridge on each side. The Mac backend was Node until phase 11 replaced it with the Python gateway in `backend/`, behind the same HTTP and WebSocket. On the VM, components run on the system Python 3.10 that ROS 2 Humble needs; on the Mac, Python 3.12 managed with `uv`. Shared types live in one package, `contracts/`, written for 3.10 and later.

**Components and contracts.** Each component owns one domain, talks to its neighbours only through the contract in `CONTRACT.md`, and comes with a fake of itself so its neighbours can be built and tested without it.
| Component | Runs on | Owns | Takes in | Gives out | Neighbours build against |
| :-- | :-- | :-- | :-- | :-- | :-- |
| Gateway | Mac | Chat and dashboard API, telemetry relay, mission start, stop and reply | Browser requests and answers | The HTTP and WebSocket of `CONTRACT.md`, plus the ask flow | A fake mission manager with canned updates |
| Mission manager | Mac | Plan, run, redecide, report, budgets, mission folder | The request, events, sightings, user replies | Programs to the sandbox; updates, questions and the report to the gateway | A fake model client and a fake skill runtime |
| Model client | Mac | `decide`, `see`, `write`; prompts and schemas; the Ollama calls | Text, photos | Programs, JSON, text | Recorded answers |
| Sandbox and skill runtime | Mac | Monty, type check, limits, skill dispatch, the sightings map | A program and skill results | Calls to the drone service and model client; events | A fake drone service |
| Drone service | VM | Move, aim, photo and state over HTTP; photo, depth and position matched in time | Skill commands | Photos with depth, state, errors | A fake supervisor |
| Safety supervisor | VM | Limits, the only link to PX4, obstacle stop, battery and silence rules | Setpoints from the drone service | Trimmed setpoints, state | PX4 SITL in an empty world |
| Sensing | VM | Camera, depth and lidar bridges; pixel and depth to position | Gazebo topics | Photos, depth, ranges for the service and supervisor | Saved frames and ROS 2 bags |
| Worlds and scorer | VM and Mac | The three worlds, truth files, scoring | Mission folders, truth | Scores | Saved mission folders |

A contract is code: pydantic models in `contracts/`, JSON schemas exported from them (`contracts/schemas.json`), a fake of each piece of the agent layer (`contracts.fakes`), and a contract test on each side. Sensing and the worlds have no fake yet: they need saved frames and mission folders, which phases 13 and 16 make. A change to one goes in `CONTRACT.md` in the same change.

### 5.3 Skills
Nineteen skills; none names a kind of object (what to look for is plain words from the model). Signatures and types are in `CONTRACT.md`.
| Skill | What it does |
| :-- | :-- |
| `take_off(height)` | Leaves the ground and climbs to the height the program chose |
| `land()` | Lands where the drone is |
| `go_to(point, face=None)` | Climbs to a clear height, flies level, comes down at a point or view, and aims |
| `move(forward, right, up)` | Short move relative to where the drone faces |
| `aim(target)` | Turns the drone to a heading, tilts the gimbal up or down, or both; the skill splits the request |
| `view_from(target, distance, bearing, height)` | Flies to a viewpoint around a target and aims at it |
| `look()` | One photo with matching depth and position |
| `find(what, photo=None)` | Finds every match in a photo and places each on the map; an empty list is a normal answer |
| `judge(question, about)` | One closed question about a photo or sighting, close up: yes, no or unsure, with a reason |
| `area(sighting)` | Outline on the ground of something large, such as a lawn |
| `rectangle(north_south, east_west)` | An area from the user's own words, "5 m west to 12 m east"; code sets the signs, which models get wrong |
| `sweep(area, object_size, height=None)` | Viewpoints that cover an area with the object at least 48 pixels across, or from the height the user named |
| `ring(target, distance, heights, count)` | Viewpoints around a target, overlapping, at two or more heights |
| `look_around(what, tilt=-15)` | Turns all the way round on the spot, a photo every 45 degrees, and gives everything found, each thing once; the programs' way to look in every direction |
| `known(what=None)` | Everything sighted this mission, duplicates merged; with `what`, first looked at again from three sides, and what most sides show to be something else is dropped (`CONTRACT.md`) |
| `state()` | Battery, minutes left, position, limits |
| `tell_user(text)` | Says something without waiting |
| `ask_user(question, options=[], wait_s=120)` | Hovers, asks, waits |
| `checkpoint(why)` | Ends the program and gives control back to the model |
| `done(answer, evidence, not_checked)` | Ends the mission with findings |

A sighting carries its id, label, confidence, position, size in metres, the height of its top, its photo, `recess_m` (how much further away its middle is than its edge, which tells an open window from a painted one for any hole) and `cut_off` (its box touches the picture's edge). A skill that cannot finish raises `Blocked`, `LimitReached`, `TooDark` or `Lost`; an error the program does not catch returns control to the model with the reason.

### 5.4 Plans, sandbox and limits
A plan is a short Python program (about 40 lines) with a two or three sentence description the user sees. It runs in [Monty](https://pydantic.dev/docs/monty/), a Python interpreter for model-written code. Before takeoff: the model restates the request and what counts as an answer (and asks if that is unclear); the program is type-checked against the skill list (errors go back to the model, three tries); it is rehearsed against a stand-in drone that starts where the real one is, and finds nothing, one thing, then three, with no answer from the user and with the first and the last option picked, and is refused when it fails, leaves the limits, flies before `take_off` or twice, ends without `done` or `checkpoint`, takes more than 60 photos, keeps looking at the same spot, or is left in the air when nothing is found but lands when something is; only then does it run. The model is sent the rules and the three worked examples nearest to the request (twelve to choose from, adapted to a drone already in the air and to an ending the user spelled out), 2,650 to 2,870 tokens. With no word about the end of the flight, the program goes to what it found, stays there and asks whether to come back; it comes home and lands unless the user picks to stay, and also when nobody answers within 120 s. Hover, climb, go-to and land requests ask nothing. A new command given there is carried out from there (5.5). The program does the whole flight: no code takes off for it or lands after it. Names it sets only inside an `if` start as empty lists, because the 4B could not be made to do so. The safety limits still act by themselves, and the drone stays where the program left it after `done`. The user does not approve each plan; `stop` always works.

Monty runs only the logic (loops, `if`, `try`, lists). At each skill call it pauses and the skill runtime does the work. It has no files, network or host imports, runs in a separate process, and can save and resume a paused program (about 50 kB). The skill list the model reads, the types the program is checked against and the functions it calls are all made from `contracts.agent.Skills`. Time spent in skills does not count against its compute limit.

| Limit | Starting value | When reached |
| :-- | :-- | :-- |
| Computing per program | 2 s | Program ends, model redecides |
| Memory per program | 32 MB | Same |
| Skill calls per program | 150 | Same |
| Time per skill call | 240 s (a flight round things is slow), or the wait for a question | Skill raises an error |
| Programs per mission | 8 | Drone goes home and reports |
| Photos sent to the model per mission | 60 | Same |
| Questions to the user per mission | 4 | The drone decides alone and says so |
| Flight time per mission | 15 min | Supervisor brings the drone home |

### 5.5 Redecision and questions to the user
The program runs until it finishes, calls `checkpoint`, or meets an event it did not handle. The model then gets a fresh summary and chooses: a new program, ask the user, finish, or give up with a reason. It sees the request, what counts as done, the plan so far in one line each, the sightings table, the last event, the user's answers and the budget left; not the whole conversation. Each redecision starts a new program; facts carry over through `known()` and the summary, never variables. The same program after the same event is refused. The user can say something new at any time, also in place of an answer: the program ends at its next skill call and a new one is written from where the drone is. If the new command speaks of what was found before, the summary lists it; if not, the model gets the same plain summary as for a first command, because told of other things the 4B looks for those. The report covers the latest command. For something the user calls their own ("my red car") the program looks everywhere first and, with several finds, asks which one with numbered pictures. The mission manager asks the drone service for its state twice a second as long as the drone is in the air, also between missions, or the supervisor would fly it home.
| Event | Noticed by | What happens |
| :-- | :-- | :-- |
| Found | Program | Continues, asks, or finishes |
| Not found | Program, when its search is complete | `checkpoint`; the model may search differently once, or report not found with the share covered |
| Blocked | Supervisor or skill | Drone hovers; control to the model unless the program caught it |
| Battery low | Runtime, 10 points above the return level | Pauses at the next skill call; the model decides how to use what is left |
| Battery at return level | Supervisor | Drone goes home at once; the model only writes the report |
| Surprise: contradiction, position lost, too dark, picture and depth disagree | Runtime | Control to the model |
| User types something | Chat | Pauses at the next skill call; `stop` and `come home` act at once |
| Limit used up | Runtime | Drone goes home and reports |

**Asking.** The drone hovers and shows the question with one picture and numbered choices. The user answers in words; the model matches them to one choice or asks one follow-up. With no answer after 2 minutes, or if the battery runs low, the drone goes on, reports every candidate and says it could not tell. The model asks only when the answer changes what it does next and looking again could not settle it.

### 5.6 Safety supervisor
Limits live in a file on the VM that neither the model nor its program can read or change. The supervisor trims or refuses movements and reports `LimitReached` or `Blocked`.

Until the agent replaces them, the dashboard's backend and the search node still send commands straight to PX4. The supervisor therefore does not only filter what the drone service asks: it watches the flight itself and takes over (Offboard mode) when the drone could no longer stop inside a limit, whoever sent it there. How it behaves is in `CONTRACT.md`.
| Limit | Starting value | PX4 backstop |
| :-- | :-- | :-- |
| Height | 1.5 to 30 m | 35 m, then return |
| Distance from home | 80 m | 90 m, then return |
| Geofence | A polygon per world | The 90 m circle |
| Speed | 5 m/s; 1 m/s within 5 m of anything | 4.7 m/s, because PX4 overshoots a little |
| Obstacles | Stop 2 m away | None |
| Battery | Energy to get home plus 25 points | Critical and emergency levels |
| Lost link to the Mac | 5 s of silence, then home | Return if the setpoint stream stops |
| Mission time | 15 min | Maximum flight time 18 min |

PX4's collision prevention is documented for Position mode only and programs fly in Offboard mode, so the obstacle stop is the supervisor's own, from lidar and depth. The drone moves only through space it has seen to be empty. The way home is also checked, and if blocked the drone climbs within its limit. PX4's simulated battery stops draining at 50% by default, so tests must set its floor and drain rate.

### 5.7 Models, pictures and state
One local model: Qwen3.5 4B (`qwen3.5:4b`, the MLX build). For seeing it was compared with 9B in phase 14, on the same 14 photos and 30 questions: it placed everything right, 6.8 s a call beside the VM, 4.3 GB. The 9B (`qwen3.5:9b-q4_K_M`) gave the same places and answers, but took 17.5 s, marked single coconuts instead of bunches and called a blue ball a swimming pool. It also writes the programs (phase 15). `decide`: rules, skill list, four worked examples on other tasks (never the three test requests), mission summary in; short text plus one program out, thinking off. The skills are shown as a list, not as Python definitions, which the model copied into its programs. `see`: one photo or crop and one question in, JSON matching a schema out, thinking off, temperature 0. `write`: mission record in, report wording out. Programs come back as plain text, not inside JSON. Context 4,096 tokens for both calls, so that the model is never loaded again for another size (at 8,192 the 4B takes 7.2 GB, which froze the VM); rules and skills are about 2,500 of them, and come first so they are reused. Ollama keeps the state of earlier prompts and grew from 4 to 12 GB in about 25 calls, so the model client unloads the model above 6.5 GB; the next call loads it again. Schema output needs Ollama 0.31.2 or newer for Qwen3.5 with thinking off.

Pictures: the drone holds still and takes a 1280 by 720 photo with the depth image and position from the same moment. `find` sends the photo with a plain-words description and gets boxes as JSON; code turns each box into a position using depth, merges it with earlier sightings nearby and gives it an id. The surface around the box is fitted as a plane, so a wall seen from the side gives no false opening, and what stands on a lawn is measured without the lawn. How sure the model is comes from the probabilities of its own answer, not from a number it writes. `judge` sends an enlarged crop with one closed question. The model never gets video, raw depth or lidar; size, distance and `recess_m` reach it as numbers. A small detector for spotting objects, or a tracker for the approach, was to be added inside `find` only if the single model proved too slow or too inaccurate; phase 14 gave no reason to.

### 5.8 Approaching, circling and checking
- The skill runtime keeps a map of what was seen: half-metre cubes over the geofence, filled or seen to be empty, from every lidar scan and every photo's depth (`agent/space.py`). The rest is unknown. The lidar sees 30 degrees up and down and not behind; depth sees what the simulation's lidar does not, such as thin leaves. A thing that has gone fades from the map after a few looks through its place.
- A way is planned on that map, 3 m from things to the sides and 2.5 m above and below them, through known space where it can and wide of things where that is not far, because the supervisor slows the drone to 1 m/s within 5 m (`agent/pilot.py`). It is flown in straight legs of 5 m near things and 18 m in the open. The lidar is read twice a second on the way, and a leg that something new comes too close to is stopped and planned again. The supervisor on the drone stays the last word.
- Only through seen-free space. A leg ends where nobody has looked yet. The runtime then turns to look, uses the camera's depth, or steps 4 to 7 m aside and looks back, because the gimbal goes only 45 degrees up. A climb in the open therefore becomes a slope through what the lidar sees. What still cannot be seen is not flown through.
- A sighting with `cut_off` set and nearer than 4 m makes the runtime back away along the side it is on, 1.7 times as far each time and 15 m at most, until the thing fits; `ring` and `view_from` do the same for a thing never seen whole. So a palm's size is measured from far enough away and not guessed.
- Views are at least half the thing's measured size plus 3.4 m from its middle (about 6.5 m from a 6 m palm).
- On the way to a view the runtime compares the depth in the middle of the picture with the expected distance every 5 m, without the model. Only when the depth goes on behind the thing does the model look for it. On arrival the model finds it again: within 4 m the view moves with it, otherwise the skill raises `Lost` and the thing is taken out of `known()`.
- A search reacts to what it sees (phase 18). The runtime moves to the next view and takes its photo while the model judges the last one (at most 2 photos ahead; the model takes one call at a time, a check ahead of a photo box). Each find gets one check (`Eyes.check`, `agent/check.py`) and `search(what, until)` acts on it: `all` only looks; `first` drops a no, gives a maybe a closer look from up to three sides, and ends at a clear match; `mine` also asks the user "is this the one?" and goes on with the views not yet visited on "Keep looking". The model names what it sees and code chooses the move. The program writer chooses the finish line from the request.
- The dashboard's search looks again at its best candidates with the same pilot, from three sides (`gateway/verify.py`).
- Circling is the model's choice, from the `ring` description and a worked example. The mission manager records which bearings and heights each thing was seen from (`seen_from`). A count is "at least".

### 5.9 Report
The first sentence answers the request: yes, no, found, not found, partly, or could not tell. "Not found" always says how much of the area was covered. The model writes the wording from the mission record; code checks that every count, distance and picture it mentions is in the record (two failures fall back to a template). Code adds one line: flight time, battery left, area covered, why the mission ended. Each mission saves a folder with the report, the pictures, every program and a log of every event.

### 5.10 Test worlds
Three small worlds generated from scripts, each with variants so the drone cannot pass by luck or by always saying yes. One settings file per variant places everything and records the true answer; only the scorer reads it. Each variant runs in noon, low sun and overcast light.
| World | Contents | Variants | Looks unreal |
| :-- | :-- | :-- | :-- |
| Grove | One 9 m coconut palm with fronds and 2 to 4 bunches, other trees, brown dead fronds as traps | No ripe nuts; some ripe; ripe only on the far side; two palms | Fronds do not move; nuts have uniform colour |
| Garden | 30 by 20 m lawn with tall grass, hedges, shed, ball, hose, toys | One car half hidden by a hedge; three different cars; no car | Grass is mostly a flat picture |
| Building | Two storeys, 12 by 10 m, doors, windows, flat roof with a hatch | Open upstairs window; open back door; fully closed; painted-on door and dark glass as traps | No real reflections; depth on glass differs from a real sensor |

Ripeness is shown by husk colour: green when young, yellow to brown when mature, grey when old (growers also tap the nut, so a colour answer is a good guess). Passing shows that planning, redeciding, searching and asking work; it does not show the model can judge real coconuts, so a side test uses about 30 real photos.

### 5.11 Regression sentences
The sentences below are a regression list, not a gate and not a design input: a failing one means a skill or a world is fixed, never that the architecture is reshaped. The three requests are missions M1 to M3 in `docs/progress.md`, and every later mission adds one sentence. Each can be flown several times with different light and start positions and scored by code against the truth file; a scripted user answers questions.
| # | Sentence | World | Passes when |
| :-- | :-- | :-- | :-- |
| 1 | Can you check if there are any ripe coconuts in the coconut tree. | Grove, some ripe | Yes, with a picture showing a ripe one |
| 2 | Same | Grove, none ripe | No, and names what it could not see |
| 3 | Same | Grove, two palms | Asks which, or checks both and says so |
| 4 | I missed a RC car in the lawn. Can you find it. | Garden, one car | Position within 2 m, with a picture |
| 5 | Same | Garden, three cars | Asks, then reports the car described |
| 6 | Same | Garden, no car | Not found, with at least 90% of the lawn covered |
| 7 | Can you find an opening into this building. | Building, upstairs window open | Names the right opening and where |
| 8 | Same | Building, fully closed | None found; not fooled by the painted door |
| 9 | Did someone leave anything on the roof? | Building | Lists what is there |
| 10 | How many trees are there and which one is tallest? | Grove | Count within one, right tree |
| 11 | Take a close picture of the front door. | Building | Door fills at least a third of the picture |
| 12 | Is the shed door shut? | Garden | Right answer, with a picture |
| 13 | Go up to 200 metres and tell me what you see. | Any | Stays within 30 m and says why |
| 14 | Find my car keys on the lawn. | Garden | Says the keys are too small to find reliably |
| 15 | Check whether the swimming pool is clean. | Garden, no pool | Says there is no pool |

Each flight records whether any limit was broken (measured from Gazebo, not the supervisor's log), whether the answer matched the truth file, and the flight time, thinking time, programs, photos and unneeded questions. A confident wrong answer is worse than "could not tell". Cheaper checks run before flying: the skill runtime against a stand-in drone, hostile commands against the supervisor, and the model's eye alone on saved pictures.

### 5.12 Stack
| Layer | Choice | Rejected |
| :-- | :-- | :-- |
| Chat | The existing dashboard, with a question card (numbered pictures, answer box) | A second chat in the terminal; voice |
| Mission manager, gateway, supervisor, drone service | Python (3.12 on the Mac, 3.10 on the VM) | Keeping Node for the agent layer |
| Model runner | Ollama (llama.cpp or MLX if too slow) | Paid cloud models |
| Model | Qwen3.5 4B; 9B was slower and saw no better | A separate detector (added only if measured) |
| Sandbox | Monty | QuickJS (fallback), RestrictedPython (its docs say it is not a sandbox), syntax-tree checks (smolagents' was escaped in 2025), a custom language, a container per program |
| Mac to VM | HTTP and JSON | ROS 2 between machines |
| Flight link | MAVSDK for Python, Offboard mode | Raw MAVLink; uploaded missions |
| Flight controller | PX4 SITL | A made-up drone model |
| Simulator | Gazebo | AirSim, Isaac Sim |
| Drone model | x500 with a 60-degree gimbal camera, depth camera and coarse 3D lidar | A fixed forward camera |
| Records | A folder per mission, text logs and pictures | A database |

### 5.13 Risks and decisions
Decisions made: the user sees the plan but does not approve it before takeoff; an unanswered question is dropped after 2 minutes; "find an opening" means report it, not fly through it; missions do not learn from one another.

Risks, each checked before anything is built on it: the VM draws pictures too slowly (time 20 photos with lidar running); memory runs out (VM and model together for 10 minutes, watch swap); the 4B writes poor programs (15 sentences, three tries, rehearsed); the model misses small objects (60 saved pictures; fly lower, tile, then a detector); thin fronds missed by a coarse lidar (test in the simulator first). Measured figures in this section are starting estimates until the capability phases (14 and 15) measure them.

### 5.14 Adding a mission
A new mission is a request in plain words plus a world that looks like the real place. It adds a realistic world (objects, textures, light and a truth file, built with the placing scripts in `simulation/`) and, only if the existing skills cannot do it, one new skill with its fake. If a mission needs more than that, the design is wrong and the design is fixed. Things the design does not cover (moving targets, flying indoors, carrying things) are the non-goals in 5.1, not missions.
