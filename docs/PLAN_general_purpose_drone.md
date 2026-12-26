# Plan: a general-purpose drone (handoff for the LLM / vision work)

Written 2026-12-26 from the design discussion with Nagulan. Read this first in a new thread. It records what was decided, what exists, what is next and what to ask the user. The architecture in `Documents/` is not redesigned; this extends Phase 4. `CONTRACT.md` stays the source of truth for ports and schemas, `docs/progress.md` for check results.

## 1. The idea in one paragraph
The user gives any task in plain language. The Mac backend (an LLM) plans it as a short sequence of general building blocks. The drone runs the blocks it can run alone (reflexes, sweeps, tracking) and sends back events and selected frames, not video. The ground (LLM, vision model, operator) makes the judgement calls. Nothing is specific to one task such as "track the car".

## 2. Where the line is drawn (agreed)
| On the drone (fast, safe, works when the link drops) | On the ground (judgement, language, memory) |
| :-- | :-- |
| Obstacle avoidance and stopping | Understanding the request, planning, choosing blocks |
| Sweeping an area; holding a position or offset | Deciding which candidate is the right one |
| A cheap detector with a parameter (colour, marker) | Open-vocabulary recognition ("white van", "open door") on candidate frames |
| Safety limits: speed, altitude, geofence, return on link loss | Mission replanning when something is found, lost or blocked |
| Sending events and a few good frames | Showing frames to the operator |

Plans are data, not code: a sequence of blocks plus handlers for events (target found, target lost, finished, blocked). No arbitrary scripts are sent to the drone. Safety limits are never part of a plan.

Building blocks: Perceive (detector with a target parameter), Act on a target (keep in view, hold an offset, hover over), Move without a target (go to, sweep, hold, return).

Frames: the drone sends candidates (a few frames, with positions and counts), not a video stream. Ground confirms or rejects and the drone holds above the chosen one.

## 3. What exists today (all passes its own check; see docs/progress.md)
- Phases 1 to 4: simulator, backend with the LLM parser, tree height, precision pad landing.
- Gimbal camera and the red-car chase (`scripts/phase4_gimbal_check.sh`).
- Step 1, obstacle guard: simulated lidar, guard that stops the drone short of a wall (`scripts/phase4_obstacle_check.sh`). Real lidar is not possible in this VM, because Gazebo's Ogre2 renderer crashes headless; the scan is computed from the world's shapes.
- Step 2, area search: `search` node (port 8094) sweeps a rectangle for a colour with the gimbal pointing straight down and returns candidates with positions and frames; backend `POST /api/drone/search`, `/candidates`, `/confirm`, AI tool `searchArea` (`scripts/phase4_search_check.sh`).

## 4. Roadmap
1. Done: obstacle guard. 2. Done: area search, straight down.
3. Done: oblique search (`look: down | forward | wiper`). The verify pass over each candidate is not built.
4. Done (Phase 5, 2026-12-26): vision model on the Mac, see [PLAN_phase5_ground_vision.md](PLAN_phase5_ground_vision.md).
5. Done (Phase 5): realistic test objects in the simulator (a van, a person, a house with an open and a closed door).
6. **Building entrance task**: fly along a facade at a safe distance, collect frames, ask the vision model "is there an open door", report positions.
7. Optional: a small detector on the drone (YOLO-World or OWL-ViT through ONNX) for real-time work.
8. Optional: a plan format and executor on the drone (blocks plus event handlers), once two or three tasks show what repeats.

## 5. The LLM / vision work
Done as Phase 5 on 2026-12-26; the text below is the starting point, kept for the record. Results: `docs/progress.md`.

Today the backend uses Ollama on the Mac with `qwen2.5-coder:7b` (`backend/src/llm.js`, overridable with `OLLAMA_MODEL`). It is text only. It falls back to a rule-based parser when Ollama is unreachable. Every automated check turns the model off, so the model's planning has never been tested in a check. Also not yet tested: the dashboard in `frontend/` (the plan's Phase 5).

Needed:
1. **Test the existing LLM planning for real**: a set of sentences with expected tool calls (`searchArea`, `hoverOverCar`, `measureTarget`, `landOnPad` ...), run against Ollama, scored. Keep it separate from the hardware-like checks, because a model is not deterministic.
2. **Choose the vision model.** Recommendation: Qwen2.5-VL 7B through Ollama (about 6 GB, free per call, roughly 5 to 15 s per image on the Mac, 16 GB RAM). One model for planning and for frames is better than two 7B models in 16 GB; test that it plans as well as the coder model, and keep the coder as the fallback. A hosted vision model needs an API key that is not set up (`ANTHROPIC_API_KEY` is empty) and costs tokens.
3. **Vision service**: `POST /api/vision/ask` with a photo and a question returns an answer, a confidence and, where supported, a box. Check: saved photos with known answers.
4. **Connect to the search**: after a sweep, ask about each candidate frame, rank, confirm confident hits, show doubtful ones to the operator.
5. Then the realistic test objects and the building entrance task (roadmap 5 and 6).

Do not download a model before the user says yes (about 6 GB onto the Mac's Ollama).

## 6. Facts a new thread needs
- Two machines: the Mac (backend, frontend; edit here) and `drone-vm` (192.168.64.3, user `droneuser`, Ubuntu 22.04 ARM64; PX4 SITL, Gazebo, ROS 2). Deploy with `scripts/deploy.sh --apply`; it does not rebuild ROS code (`simulation/phase4_build.sh --companion-only`). Follow `CLAUDE.md` (detached tmux, HEADLESS=1, logs in /tmp, timeout-bounded checks).
- VM disk: the root volume was grown from 30 GB to 60 GB on 2026-12-26 (31 GB free). Mac: about 217 GB free. VM has 6 cores, about 10 GB RAM, no GPU for compute, no PyTorch or ONNX installed.
- Gazebo's Ogre2 renderer crashes headless on the VM, so cameras use Ogre 1 on the VM desktop (`CAMERA=1`).
- PX4 commands from the companion go to `/fmu/in/vehicle_command_v1`; the unversioned topic silently does nothing.
- Known flake: about one run in ten of the tree/pad or gimbal checks fails at takeoff ("did not reach 5 m in 60 s"), cause not found. Never reuse a warm simulation between runs (PX4 flies home when the backend exits). An idle node that subscribes to the camera slows the car tracker; subscribe only while needed.
- Search limits today: colour only, straight-down view (being fixed in roadmap 3), no steering around obstacles (the guard stops the search).
- The user's own edits in `docs/ARCHITECTURE_AND_SETUP.md` must not be included in a commit. Do not commit, push or open a PR unless the user asks.
