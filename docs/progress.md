# Progress

The single place for what is done, what is pending and what is open. A phase is done only when its self-check passes; the check's date and output go in the log below. Numbering follows this table, not the five-step flow in `Documents/` (its "Phase 5: the interface" is Phase 6 here).

## Phases
| Phase | Scope | Self-check | Status |
| :-- | :-- | :-- | :-- |
| 1 | PX4 SITL, MicroXRCEAgent, ROS 2 odometry subscriber | `simulation/phase1_check.sh` | Done (2026-12-25) |
| 2 | Takeoff, climb and land in PX4 SITL; optional Gazebo window | `simulation/phase2_check.sh` | Done (2026-12-25) |
| 3 | Mac backend as the ground station: telemetry, takeoff, land over the network | `scripts/phase3_check.sh` | Done (2026-12-25) |
| 4 | Camera drone: tree height, precision landing on a marked pad, gimbal car chase, obstacle guard, area search (down, tilted and wiping views) | `scripts/phase4_check.sh`, `phase4_gimbal_check.sh`, `phase4_obstacle_check.sh`, `phase4_search_check.sh` | Done (2026-12-26) |
| 5 | Ground vision and LLM: questions about photos, real planning tests, realistic test objects, "find the white van" ranked by the vision model | `scripts/phase5_vision_check.sh`, `scripts/phase5_search_check.sh` | Done (2026-12-26) |
| 6 | Dashboard: typed commands, real telemetry, candidate pictures with the vision model's ranking and a confirm button, live video | not written | Pending |
| 7 | Building entrance task: fly along a facade at a safe distance, collect close side-on pictures, ask the vision model "is there an open door", report positions. Includes the verify pass: fly up close to each search candidate before ranking it | not written | Pending |
| 8 | A small detector on the drone (YOLO-World or OWL-ViT through ONNX) for real-time work without the Mac | not written | Pending, optional |
| 9 | A plan format and executor on the drone (blocks plus event handlers) once two or three tasks show what repeats | not written | Pending, optional |

Design behind the phases, and why it is split between the drone and the Mac: `docs/ARCHITECTURE_AND_SETUP.md`.

## Open items
Everything known to be missing, unreliable or untested. Fix one, then delete it here and say so in the log. Interface limits live here, not in `CONTRACT.md`.

**Next phases need these**
- The dashboard in `frontend/` came from the VM and has never been built or run. It shows a hardcoded 12.4 m, reads no real result and has no video. No operator can confirm a candidate yet except through the API (Phase 6).
- Opening a door is judged unreliably: the vision model gave the open door a likelihood of 0.41 and called it "no". Phase 7 needs a better question, a closer picture or a different model, and a test on a house with the doors at several angles.
- There is no verify pass in the search; a candidate is judged from one picture taken while sweeping (Phase 7).

**Vision and planning**
- The vision model and the `any` detector have been tried only on simulator pictures over a plain lawn. Grass, gravel or paving with strong patterns will give false candidates, and things about as dark and dull as the ground are missed.
- The `likely`, `possible` and `unlikely` limits (0.5 and 0.05) come from those pictures. Set them again with real photos.
- The model is cautious: of 17 plain yes/no questions on saved photos it answered 3 wrongly, always a "no" to a right photo. Ranking by likelihood works; the plain answer does not.
- Judging is one candidate at a time, about 10 s each, so a search with ten candidates takes about 100 s longer to answer. The Mac has 16 GB and was using 17 GB of swap while the coder and vision models both ran.
- The rule-based parser, used only when Ollama is unreachable, has no search by target: "find the white van" is not understood without a model.
- The planner is scored on 18 sentences (`eval_planner.js`). A model is not deterministic, so a score can move; add sentences when a real request fails. Only the coder plans well; the vision model got 14 of 18 and swapped north for south.
- Box coordinates are scaled back from the size Ollama gives the model (`modelSize` in `vision.js`). The lower limit was confirmed on a 640 x 480 photo; the upper limit (large photos) is the runner's default and untested.
- No HTTP port has authentication: the backend (4000) and the companion nodes (8090 to 8094) are for a trusted network only. `/api/vision/ask` accepts bodies of 15 MB.

**Search**
- Search needs the drone airborne and the area free of obstacles at the flying height; the guard stops the search rather than steering round.
- Looking down misses things under trees or roofs. Tilted views place things less exactly (within about 0.3 m in the garden check; expect more in the field).
- `any` ignores things cut off by the picture's edge and sightings more than 2 m outside the area, and merges sightings within 3 m, so two things closer than that become one candidate.

**Obstacle guard and safety**
- Speed, altitude and geofence limits and a return on link loss are not set by this project; only PX4's own failsafes and the obstacle stop exist. A plan can ask for any altitude from 2 to 40 m in a search and any takeoff height.
- The guard stops the drone but never steers round anything, and watches only horizontal movement toward an obstacle; climbing and descending are not checked.
- The simulation's lidar is computed from boxes, ellipsoids and cylinders at the drone's own height; a low obstacle, a mesh or anything below the drone is invisible to it. A real lidar is untested. Gazebo's own lidar needs the Ogre 2 renderer, which crashes on the VM.
- PX4's own collision prevention works only in manual flight.

**Car, tree and pad tasks**
- The car is found by colour only: any other red object would be followed. It must be on flat ground and no faster than about 5 m/s.
- The gimbal is controlled from the ground at about 2 Hz; a faster loop on the drone would hold a fast car more tightly.
- Only trees can be measured: `target_object` is echoed back, not used to choose what to look for.
- The landing gear hides parts of the downward camera's view, so a pad directly behind a leg may not be seen.
- `fly-to` is covered by the car chase only; the `flyTo` AI tool has no check of its own.

**Simulation and environment**
- About one run in ten of the tree, pad or gimbal checks fails at takeoff ("did not reach 5 m in 60 s") or, once, a precision landing that did not disarm within 60 s. Cause not found.
- Never reuse a warm simulation between runs: PX4 flies home when the backend exits, so every check starts its own.
- `phase2_check.sh` sets `NAV_DLL_ACT` to 0, which persists in the VM's PX4 parameters; Phase 3 ran with it restored to 2. Real hardware must not use 0.
- Cameras need the VM desktop logged in (`CAMERA=1`, Ogre 1), because Ogre 2 hangs headless.
- The Mac address `192.168.64.1` is assumed to stay fixed on the UTM network.
- PX4 turns the nose toward its destination when repositioning, so the heading changes in flight.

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
- 2026-12-26: Obstacle guard (Phase 4). A node on the drone's computer reads a lidar scan and takes over with a stop when the drone flies toward something inside its stopping distance. Check from a fresh start, run three times: flying west at 5 m/s with nothing ahead it flew to 29 m without a false stop; with a wall 60 m west it stopped 10.0 to 10.4 m short of it and reported the stop; flying back it was not blocked and the state returned to clear. `[obstacle] PASS`. Phases 1, 2, 3, the Phase 4 tree and pad check and the gimbal check all still pass.
- 2026-12-26: Limits found. PX4's own collision prevention works only in manual flight. The Gazebo lidar needs the Ogre 2 renderer, which crashes on the VM (with Ogre 1 it returns 0.1 m everywhere), so the simulation uses a computed scan; the guard code is the same on a real lidar. PX4 listens for companion commands on `/fmu/in/vehicle_command_v1`: the unversioned topic silently went nowhere and cost several test runs.
- 2026-12-26: Area search (Phase 4). Given a colour and a 20 x 30 m rectangle, the drone flew a lawn-mower sweep at 6 m by itself and returned candidates with positions and their best frames. In the garden check (fresh start, run 4 times) it reported two red candidates, the RC car and a red flower pot, each placed within 0.30 m of the true position by Gazebo, ignored the blue toy car, and after the test confirmed the RC car it hovered 0.27 to 0.43 m above it. The sweep took 39 to 41 s. `[search] PASS`.
- 2026-12-26: Found on the way: an idle node subscribed to the camera slowed the car tracker enough to make the gimbal follow fail (lag up to 5.6 m); the search node now listens only while searching. Follow errors are 0.5 to 1.8 m again; the check's tolerance is 2.5 m.
- 2026-12-26: Known flake, not fixed: roughly one in ten runs of the Phase 4 or gimbal checks fails at takeoff ("did not reach 5 m in 60 s") or, once, a precision landing that did not disarm within 60 s. Six repeated takeoff and land runs on the camera simulation all passed, so the cause is not found. Warm simulations are unreliable: PX4 returns to launch when the backend exits, so each check should start its own simulation.
- 2026-12-26: Grew the drone-vm root volume from 30 GB to 60 GB (lvextend -r into the 30 GB that was unallocated). Free space 1.3 GB -> 31 GB.
- 2026-12-26: Oblique search. The search request takes `look` (`down`, `forward`, `wiper`) and `pitch_deg`; the backend tilts the gimbal and the wiper swings it, the node places sightings from the measured camera attitude. Garden check (fresh start) now also has a red sign (1 m wide, red on both faces): the down sweep saw it 0.3 m off (the 114-degree camera sees upright things from the side even when looking down, so my earlier claim that it would be missed was wrong), the forward sweep took 31 s against 40 s and found it 0.24 to 0.32 m off, the wiper sweep found it 0.28 m off; the blue toy car was never reported. `[search] PASS`. Not built: a verify pass that flies up close to each candidate. Re-run after the change: Phases 1 to 3, tree and pad, gimbal car, wall: all PASS.
- 2026-12-26: Phase 5, models. The Ollama already on the Mac (0.40.15) is reused; `qwen2.5vl:7b` (6.0 GB) added next to `qwen2.5-coder:7b`, and nothing was deleted. First test of real planning, 18 sentences: coder 18 of 18, vision model 14 of 18 (three times it searched 15 m south instead of north), so the coder keeps planning. The planner prompt now covers searching for a described thing.
- 2026-12-26: Phase 5, photos. `scripts/phase5_vision_check.sh`: PASS. For each of four descriptions (white van, red car, person, open door) the right photos scored 0.16 to 0.83 and the wrong ones at most 0.0043, and the van's box in a whole frame overlapped the true one by 0.88. Plain yes/no: 14 of 17 right; the three misses are a cautious "no" to the van from above, the red car from the side and the open door. No false yes. About 10 s for each new picture.
- 2026-12-26: Phase 5, flight. `scripts/phase5_search_check.sh` from a fresh start with the real models, one typed command: the van first in all 3 flights (likelihood 0.42, 0.38, 0.32, placed 0.2 to 0.6 m from its true place), the red car and the person at most 0.0013; 88 s from command to ranked list. The first flight failed the check, which then also demanded a plain "yes" for the van; the check now needs the van first and not ruled out, and the red car ruled out. The limits for `likely`, `possible` and `unlikely` were set from these simulator pictures.
- 2026-12-26: Re-run after the Phase 5 changes: Phase 3, tree and pad, gimbal car, wall and garden search all PASS.
- 2026-12-26: Documents merged so each purpose has one file. The two plan files and `simulation/README.md` (a second, partly stale copy of the VM setup) are removed; their design went into `docs/ARCHITECTURE_AND_SETUP.md`, the phase list and every open item into `docs/progress.md`, and `CONTRACT.md` lost its separate list of gaps. Phases are numbered once, with no old or new. No code changed.
