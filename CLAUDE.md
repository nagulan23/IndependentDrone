# IndependentDrone

Source of truth: `Documents/` (original design and stack; do not redesign), `docs/ARCHITECTURE_AND_SETUP.md` (how the system is split and set up), `CONTRACT.md` (ports, schemas), `docs/progress.md` (phases, open items, log).

## Documents
One document per purpose, edited in place. Do not add a second plan, handoff or guide for something a document already covers, and do not label work as old or new phases. A new phase goes in the phase table in `docs/progress.md`; a new limit or defect goes in its Open items; an interface change goes in `CONTRACT.md` in the same change.

## Two machines
| Where | Runs | Path |
| :-- | :-- | :-- |
| Mac (this machine) | `frontend/` (React), `backend/` (Python), `contracts/` (shared types, Python 3.10 and later) | this repo |
| `drone-vm` (192.168.64.3, `droneuser`, Ubuntu 22.04 ARM64) | PX4 SITL, Gazebo, MicroXRCEAgent, ROS 2 Humble | `~/IndependentDrone` |

- Edit on the Mac, then deploy. Do not edit the VM copy.
- Preview a deploy: `scripts/deploy.sh`. Apply it: `scripts/deploy.sh --apply`. It uses rsync, never deletes VM files, and skips `backend/`, `frontend/` and `.venv/`.
- Python on the Mac: `uv sync` in the repo root builds `.venv` (Python 3.12) from `uv.lock`. After adding a package to a `pyproject.toml`, run it again and commit `uv.lock`. A changed type in `contracts/` also needs `uv run python -m contracts.schema > contracts/schemas.json`.
- Run VM commands with a limit: `ssh -o BatchMode=yes -o ConnectTimeout=10 drone-vm '<command>'`.
- `sudo` on the VM is the user's step. Give them the exact command.

## Long-running processes (strict)
NEVER run PX4 SITL, Gazebo, MicroXRCEAgent, ROS 2 nodes, or dev servers in the foreground.
- Always use a detached, named tmux session, with the log in `/tmp/<name>.log`:
  `tmux new-session -d -s <name> "<command> > /tmp/<name>.log 2>&1"`
- Always set `HEADLESS=1` for PX4 and Gazebo. The only exception is the opt-in Gazebo window (`GUI=1`), which still runs in its own tmux session.
- Read logs with `tail -n 50 /tmp/<name>.log`, never `tail -f`.
- Long builds follow the same tmux rule.
- Stop only sessions you started, by name.

## Commands (run on `drone-vm` from `~/IndependentDrone` unless it says Mac)
- Build: `simulation/phase1_build.sh`
- Start / stop: `simulation/phase1_up.sh` / `simulation/phase1_down.sh`. Add `GUI=1` to the start command to see Gazebo in the VM desktop (UTM window).
- Self-checks: `simulation/phase1_check.sh` (odometry), `simulation/phase2_check.sh` (takeoff and land; start the sim first)
- Unit tests (Mac): `uv run pytest` (backend and contracts, about 1 to 2.5 minutes with the simulation running, nothing else needed; the gate scripts allow 300 s).
- Phase 3 (Mac): `scripts/phase3_check.sh` starts the sim if needed, links PX4 to this Mac (`simulation/phase3_link.sh`), and runs `backend/checks/drone.py`. Run the backend itself with `cd backend && uv run gateway > /tmp/backend.log 2>&1 &` (no tmux on the Mac).
- Phase 4: build the camera bridge once on the VM with `simulation/phase4_build.sh` (long, use tmux). Start with `CAMERA=1 simulation/phase1_up.sh` (needs the VM desktop logged in). Check from the Mac: `scripts/phase4_check.sh` (tree, pad) `scripts/phase4_gimbal_check.sh` (red car with the gimbal) and `scripts/phase4_obstacle_check.sh` (stops short of a wall), `scripts/phase4_search_check.sh` (sweeps a garden for a red RC car, then a tilted sweep for a red sign).
- Phase 5 (Mac, needs Ollama running with `qwen2.5-coder:7b` and `qwen3-vl:8b-instruct`): `scripts/phase5_vision_check.sh` (models only, nothing flies) and `scripts/phase5_search_check.sh` ("find the white van"). Compare planners with `cd backend && uv run python -m checks.planner <model> [<model>]`, vision models with `checks.bakeoff_vision`.
- Phase 6: install the live video library once on the VM with `simulation/phase6_build.sh`. Check from the Mac: `scripts/phase6_check.sh` (the dashboard in Chrome, with the real models; needs Google Chrome). Run the dashboard with the backend running: `cd frontend && npm run dev > /tmp/frontend.log 2>&1 &`, then http://localhost:3000.
- Phase 10 (Mac): `scripts/phase10_check.sh` runs the Phase 2 check (plain drone) and the Phase 3 check (camera drone) 20 times in turn from fresh starts, compares the reported height with Gazebo's, and counts the pictures each vision node gets during a sweep. About 40 minutes; run it in the background. `PART=pictures` (about 2 minutes) or `PART=takeoff` runs one half; `RUNS=3` does fewer runs.
- Phase 12: `simulation/phase12_check.sh` (on the VM, camera simulation, about 8 minutes, in tmux) sends commands that ignore every limit and measures the result in Gazebo. Name parts (`too_high`, `into_a_wall`, ...) to run only those. The limits are in `simulation/worlds/companion.limits.json`; the supervisor reads them once, at the start.
- Phase 13: `simulation/phase13_check.sh` (on the VM, camera simulation, about 12 minutes, in tmux) hovers 10 minutes in front of an arch that is one mesh, and compares cameras, depth and lidar with Gazebo's truth. `simulation/phase13_check.sh 60` is a try-out and never a pass. Everything put into a world needs a `<collision>`, or the lidar does not see it.
- Phase 14 (Mac, needs Ollama with `qwen3.5:4b`): `scripts/phase14_check.sh` (about 10 minutes, run it in the background) flies round a scene of known things and traps, takes 14 photos with depth, and scores what the model finds and judges against Gazebo's truth. `PHOTOS=<folder>` scores the photos of an earlier flight and flies nothing, `AGENT_MODEL=<name>` tries another model. Textures and meshes of the scene come from `simulation/make_surfaces.py` (Mac); Gazebo keeps a mesh by its file name, so restart the simulation after changing one.
- Phase 15 (Mac, needs Ollama with `qwen3.5:4b`, not the VM): `scripts/phase15_check.sh` (about 10 minutes, run it in the background) stops hostile programs, resumes a saved one, and scores the programs the model writes for 20 sentences. From `backend/`, `uv run python -m checks.programs --only 7,13` tries single sentences and `--others` 16 others, `--second` a tuning list of 20, `--third` a tuning list of 40, `--unseen` 20 sentences never to tune on (they are used up once a result led to a change), `--pairs` 5 requests about two things, scored in a garden where each thing has its own place, `--runs 3` repeats the list, `--min-asks 8` also fails when fewer ask at the thing whether to come back; `--save <folder>` keeps the programs. `python -m checks.program_flight "<request>"` flies one for real over the phase 14 scene (camera simulation, linked). One Ollama run at a time: a second one swaps the Mac. Keep the Mac awake for a whole session with one `caffeinate -dims -t <seconds> &`: a `caffeinate` around each run lets it sleep in between, and a session once lost 8 hours of a 10-hour scoring job that way.
- Models in the cloud: name one as `gemini/<model>`, `groq/<model>`, `openrouter/<model>` or `mistral/<model>` in `AGENT_MODEL`, `AGENT_VISION_MODEL` or as the argument of `checks.programs` and `checks.eyes <photo folder>`; keys go into `backend/.env` (see `.env.example`), never into git, a log or a message. The phase gates themselves need an Ollama model.
- Phase 16 (Mac, needs Ollama with `qwen3.5:4b` and Google Chrome, not the VM): `scripts/phase16_check.sh` (about 2 minutes) gives missions in words on the real page with a made-up drone. `cd backend && uv run python -m checks.mission_flight` flies two commands in one real flight over the phase 14 scene (camera simulation, linked, about 7 minutes). Missions are kept in `missions/<id>/` (not in git).
- Phase 17 (Mac, needs Ollama with `qwen3.5:4b`): `scripts/phase17_check.sh` (about 12 minutes, run it in the background) flies round a wall, over a building, round a palm and out from under a roof, and compares with Gazebo's truth. `PARTS="wall lost"` flies single parts; with a simulation of your own running, `cd backend && uv run python -m checks.around <part>` after `simulation/phase17_truth.sh place` and `start`. When a way is not found, the check keeps what the drone had seen in `/tmp/phase17_<part>.npz`. `python -m checks.mission_flight pick` (after `phase17_truth.sh place mission` and `start`) finds two toy cars behind a wall and picks one by its number. `python -m checks.confirm_flight` (camera simulation with `phase4_car.sh` and `phase14_objects.sh place`, linked; about 5 minutes) shows that a blue car taken for a red toy car is dropped by `known()` and the red one stays.
- tmux sessions: `phase17_truth` (phase 17 check only), `px4`, `xrce_agent`, `odometry`, `supervisor`, `drone_service`, `gz_gui` (GUI only), `gz_sim`, `camera_bridge`, `tree_measurement`, `landing_pad`, `car_tracker`, `car_mover`, `sim_lidar`, `search`, `video` (camera only)

## Verification gate
- Every phase has an automated self-check bounded by `timeout` that exits non-zero on failure.
- Mark a phase done in `docs/progress.md` only after its self-check passes, and record the date and output.
- Do not start the next phase until the current one passes and the user agrees.
- When an interface changes, update `CONTRACT.md` in the same change.
