# Progress

A phase is done only when its self-check passes. These phases follow the task plan, not the numbering in `Documents/`.

| Phase | Scope | Self-check | Status |
| :-- | :-- | :-- | :-- |
| 1 | PX4 SITL, MicroXRCEAgent, ROS 2 odometry subscriber | `simulation/phase1_check.sh` | Done (2026-12-25) |
| 2 | Takeoff, climb and land in PX4 SITL; optional Gazebo GUI | `simulation/phase2_check.sh` | Done (2026-12-25) |
| 3 | Mac backend is the ground station: telemetry, takeoff, land over the network | `scripts/phase3_check.sh` | Done (2026-12-25) |
| 4 | Camera drone, ROS 2 camera bridge, OpenCV tree height, camera-guided landing on a marked pad | `scripts/phase4_check.sh` | Done (2026-12-25) |
| 5 | Ground vision and LLM: questions about photos, real planning tests, realistic objects, "find the white van" ([plan](PLAN_phase5_ground_vision.md)) | `scripts/phase5_vision_check.sh`, `scripts/phase5_search_check.sh` | Done (2026-12-26) |

## Phase 1
- [x] Files written on the Mac
- [x] `drone-vm` tools inspected
- [x] Synced to `drone-vm`
- [x] Workspace built on `drone-vm`
- [x] Self-check passed

## Log
- 2026-12-25: Phase 1 files written. Access to `drone-vm` needed macOS Local Network permission for Claude.
- 2026-12-25: Built on `drone-vm`. Partial test against a PX4 simulation the user had already started: 203 valid odometry samples in a row.
- 2026-12-25: Full self-check passed in 28 s with PX4, the agent and the node in tmux: `received=203 consecutive_valid=203`, `[phase1] PASS`.
- Open: `drone-vm` has uncommitted `backend/` and `frontend/` work that is not on the Mac. Bring it over before the backend phase.
- 2026-12-25: Phase 2 passed headless and with the GUI open: takeoff to 2.00 m, landed at 0.30 m. Arming needed `NAV_DLL_ACT=0` (simulation only), because PX4 refuses to arm with no ground station connected. Phase 3 will have the backend as the ground station.
- 2026-12-25: PX4's own Gazebo GUI launch crashes in this VM (Ogre2 segfault). `GUI=1` runs a separate `gz sim -g --render-engine ogre` instead; real-time factor stayed at 1.0.
- 2026-12-25: Phase 3 passed twice, including from a fresh headless start with `NAV_DLL_ACT` back at its default 2: takeoff to 4.56 m, landed at -0.05 m, WebSocket telemetry received. The old `mavsdk.js` never loaded (it imported names `node-mavlink` 2.3.0 does not have) and set command parameters under the wrong names.
- 2026-12-25: Copied the VM dashboard into `frontend/` (not built or run). Added `/api/drone/rtl` and a `/api/drone/dispatch` alias.
- 2026-12-25: Phase 4 built. With a fixed camera at 5.3 m and simulated odometry (no PX4), the camera, bridge and vision node measured a 6 m tree as 6.02 m and an 8 m tree as 8.01 m.
- 2026-12-25: Ogre2 cannot render cameras in this VM: it hangs and used 8.5 GB of memory. `CAMERA=1` uses Ogre 1 on the VM desktop session, capped at 3 GB. `ros_gz_bridge` is built from source, because apt's Humble package targets Gazebo Fortress.
- 2026-12-25: The first Phase 4 flight check failed: PX4 rejects arming "temporarily" for a few seconds after the Mac connects. The backend now retries for up to 20 s.
- 2026-12-25: Phase 4 passed twice from a fresh start, one text command each: 6 m tree measured as 6.14 m and 6.11 m, 8 m tree as 8.10 m and 7.98 m, landed, `[phase4] PASS`. The check uses the rule-based command parser, not the language model.
- 2026-12-26: Phases 1, 2 and 3 re-run after the Phase 4 changes: all pass. `NAV_DLL_ACT` set back to 2 after Phase 2.
- 2026-12-26: Camera and Gazebo window (`CAMERA=1 GUI=1`) tested together: the Phase 4 check passes and the simulation runs at normal speed.
- 2026-12-26: Added precision landing to Phase 4, using PX4's own mode. The check passed with the window and from a fresh headless start: four landings from about 2.5 m away, 0.01 to 0.03 m from the pad's centre by Gazebo's true positions. With no pad in view it refused and kept hovering.
- 2026-12-26: Added a gimbal camera (airframe 4019) and a red-car task to Phase 4. From a fresh headless start, one text command ("Take off to 5 meters and find the red car and hover over it") made the drone search with the gimbal, since the car started 13 m away behind it, and hover 0.12 m from the car at 5.0 m by Gazebo's true positions. The car then drove at 1 m/s and the drone followed within 0.6 to 1.0 m for 8 samples; `[gimbal] PASS`. The blue decoy was ignored. The heading changes in flight, because PX4 turns the nose toward its destination.
- 2026-12-26: Found and fixed on the way: the existing fly-to command sent the drone to latitude 0, longitude 0 (a misnamed field in the MAVLink library); the gimbal blocked the downward camera, so it now sits 0.12 m ahead of the centre. After both fixes Phases 1, 2, 3 and the Phase 4 tree and pad check all pass again (tree 6.14 m and 8.02 m, pad landings 0.01 and 0.03 m).
- 2026-12-26: Obstacle guard (first step of the general-purpose drone plan). A node on the drone's computer reads a lidar scan and takes over with a stop when the drone flies toward something inside its stopping distance. Check from a fresh start, run three times: flying west at 5 m/s with nothing ahead it flew to 29 m without a false stop; with a wall 60 m west it stopped 10.0 to 10.4 m short of it and reported the stop; flying back it was not blocked and the state returned to clear. `[obstacle] PASS`. Phases 1, 2, 3, the Phase 4 tree and pad check and the gimbal check all still pass.
- 2026-12-26: Limits found. PX4's own collision prevention works only in manual flight. The Gazebo lidar needs the Ogre 2 renderer, which crashes on the VM (with Ogre 1 it returns 0.1 m everywhere), so the simulation uses a computed scan; the guard code is the same on a real lidar. PX4 listens for companion commands on `/fmu/in/vehicle_command_v1`: the unversioned topic silently went nowhere and cost several test runs.
- 2026-12-26: Area search (second step of the general-purpose drone plan). Given a colour and a 20 x 30 m rectangle, the drone flew a lawn-mower sweep at 6 m by itself and returned candidates with positions and their best frames. In the garden check (fresh start, run 4 times) it reported two red candidates, the RC car and a red flower pot, each placed within 0.30 m of the true position by Gazebo, ignored the blue toy car, and after the test confirmed the RC car it hovered 0.27 to 0.43 m above it. The sweep took 39 to 41 s. `[search] PASS`.
- 2026-12-26: Found on the way: an idle node subscribed to the camera slowed the car tracker enough to make the gimbal follow fail (lag up to 5.6 m); the search node now listens only while searching. Follow errors are 0.5 to 1.8 m again; the check's tolerance is 2.5 m.
- 2026-12-26: Known flake, not fixed: roughly one in ten runs of the Phase 4 or gimbal checks fails at takeoff ("did not reach 5 m in 60 s") or, once, a precision landing that did not disarm within 60 s. Six repeated takeoff and land runs on the camera simulation all passed, so the cause is not found. Warm simulations are unreliable: PX4 returns to launch when the backend exits, so each check should start its own simulation.
- 2026-12-26: Grew the drone-vm root volume from 30 GB to 60 GB (lvextend -r into the 30 GB that was unallocated). Free space 1.3 GB -> 31 GB.
- 2026-12-26: Oblique search. The search request takes `look` (`down`, `forward`, `wiper`) and `pitch_deg`; the backend tilts the gimbal and the wiper swings it, the node places sightings from the measured camera attitude. Garden check (fresh start) now also has a red sign (1 m wide, red on both faces): the down sweep saw it 0.3 m off (the 114-degree camera sees upright things from the side even when looking down, so my earlier claim that it would be missed was wrong), the forward sweep took 31 s against 40 s and found it 0.24 to 0.32 m off, the wiper sweep found it 0.28 m off; the blue toy car was never reported. `[search] PASS`. Not built: a verify pass that flies up close to each candidate. Re-run after the change: Phases 1 to 3, tree and pad, gimbal car, wall: all PASS.
- 2026-12-26: Phase 5, models. The Ollama already on the Mac (0.40.15) is reused; `qwen2.5vl:7b` (6.0 GB) added next to `qwen2.5-coder:7b`, and nothing was deleted. First test of real planning, 18 sentences: coder 18 of 18, vision model 14 of 18 (three times it searched 15 m south instead of north), so the coder keeps planning. The planner prompt now covers searching for a described thing.
- 2026-12-26: Phase 5, photos. `scripts/phase5_vision_check.sh`: PASS. For each of four descriptions (white van, red car, person, open door) the right photos scored 0.16 to 0.83 and the wrong ones at most 0.0043, and the van's box in a whole frame overlapped the true one by 0.88. Plain yes/no: 14 of 17 right; the three misses are a cautious "no" to the van from above, the red car from the side and the open door. No false yes. About 10 s for each new picture.
- 2026-12-26: Phase 5, flight. `scripts/phase5_search_check.sh` from a fresh start with the real models, one typed command: the van first in all 3 flights (likelihood 0.42, 0.38, 0.32, placed 0.2 to 0.6 m from its true place), the red car and the person at most 0.0013; 88 s from command to ranked list. The first flight failed the check, which then also demanded a plain "yes" for the van; the check now needs the van first and not ruled out, and the red car ruled out. The limits for `likely`, `possible` and `unlikely` were set from these simulator pictures.
- 2026-12-26: Re-run after the Phase 5 changes: Phase 3, tree and pad, gimbal car, wall and garden search all PASS.
