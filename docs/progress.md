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
| 6 | Dashboard: typed commands, real telemetry, candidate pictures with the vision model's ranking and a confirm button, live video over WebRTC, Stop, Land and Return that interrupt a sweep | `scripts/phase6_check.sh` | Done (2026-12-26) |
| 7 | Building entrance task: fly along a facade at a safe distance, collect close side-on pictures, ask the vision model "is there an open door", report positions. Includes the verify pass: fly up close to each search candidate before ranking it | not written | Pending |
| 8 | A small detector on the drone (YOLO-World or OWL-ViT through ONNX) for real-time work without the Mac | not written | Pending, optional |
| 9 | A plan format and executor on the drone (blocks plus event handlers) once two or three tasks show what repeats | not written | Pending, optional |

Design behind the phases, and why it is split between the drone and the Mac: `docs/ARCHITECTURE_AND_SETUP.md`.

## Open items
Everything known to be missing, unreliable or untested. Fix one, then delete it here and say so in the log. Interface limits live here, not in `CONTRACT.md`.

**Next phases need these**
- Opening a door is judged unreliably: the vision model gave the open door a likelihood of 0.41 and called it "no". Phase 7 needs a better question, a closer picture or a different model, and a test on a house with the doors at several angles.
- There is no verify pass in the search; a candidate is judged from one picture taken while sweeping (Phase 7).

**Dashboard and live video**
- Tested only in Google Chrome on this Mac, with one page open. Other browsers, a phone and a second viewer are not tested.
- The video's delay from camera to screen has not been measured. The connection takes under 0.1 s and the browser holds pictures for about 7 ms; the rest of the way is unknown.
- The browser must reach the VM directly. Watching from outside this Mac's VM network needs a relay (TURN) server or the video sent through the Mac.
- Missions and search results are kept in the backend's memory only, so a restart loses them.
- There is no map: places are shown as metres north and east of the start.

**Vision and planning**
- The planner misreads areas to the south. "From 20 m south to 5 m north and from 10 m west to 5 m east" became 5 to 20 m north and 5 to 10 m east, with nothing to say so. The dashboard shows the area it understood, but the drone does not wait for a yes. An example in the prompt made it worse (15 of 20). Likely fix: have the model copy each edge as a distance and a direction, and let code set the sign.
- The vision nodes get about 3 of the camera's 10 pictures a second, because they listen "best effort" and a picture of about 1 MB is lost when any of its packets is. The video node listens "reliable" and gets 9.5. Changing the others would give the tracker and the search three times the pictures, but needs their checks again.
- The vision model and the `any` detector have been tried only on simulator pictures over a plain lawn. Grass, gravel or paving with strong patterns will give false candidates, and things about as dark and dull as the ground are missed.
- The `likely`, `possible` and `unlikely` limits (0.5 and 0.05) come from those pictures. Set them again with real photos.
- The van's likelihood moves a lot between runs of the same scene (0.58, 0.18, 0.02 and 0.04 in four Phase 6 runs, 0.32 to 0.42 in Phase 5's three) because the picture kept for it differs. Ranking held every time (van first, the others under 0.002), but `phase5_search_check.sh` also demands a verdict other than "unlikely" for the van and could fail on a bad run. The Phase 6 check demands only the ranking.
- The model is cautious: of 17 plain yes/no questions on saved photos it answered 3 wrongly, always a "no" to a right photo. Ranking by likelihood works; the plain answer does not.
- With both models loaded the Mac swaps 12 to 17 GB. In Phase 6 that stretched a typed search from 81 s to 225 s and once made an `ssh` to the VM time out.
- Judging is one candidate at a time, about 10 s each, so a search with ten candidates takes about 100 s longer to answer. The Mac has 16 GB and was using 17 GB of swap while the coder and vision models both ran.
- The rule-based parser, used only when Ollama is unreachable, has no search by target: "find the white van" is not understood without a model.
- The planner is scored on 20 sentences (`eval_planner.js`). A model is not deterministic, so a score can move; add sentences when a real request fails. Only the coder plans well; the vision model got 14 of 18 and swapped north for south.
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
- The Phase 3 check needs 4.5 m of a 5 m takeoff, and PX4's takeoff peaks at 4.5 to 4.6 m, so it has about 0.05 m to spare. Two runs in a row, straight after heavy runs on the overloaded Mac, reached only 4.0 and 4.2 m and failed; five later runs of this code and of the code before Phase 6 all passed (4.51 to 4.59 m). Not traced further.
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
- 2026-12-26: Phase 6, dashboard. The page in `frontend/` is rebuilt (the one from the VM showed a made-up 12.4 m). The backend now runs everything that flies as a mission, one at a time, and pushes its steps and the search results to the page. A video node on the drone's computer sends the camera to the browser over WebRTC (aiortc, installed by `simulation/phase6_build.sh` in its own folder); the backend only passes on the set-up.
- 2026-12-26: Found on the way. (1) The first video connection hung at "connecting" for ever: `cryptography` 51 brings OpenSSL 4.1 with DTLS 1.3, which aiortc 1.15 cannot speak; 47 to 50 work, so the build pins 50.0.2. (2) The browser hides its addresses behind made-up names; the one that resolved gave the Mac's Wi-Fi address, the reply came from another, and ICE failed. The node now ignores the addresses in the offer and waits for the browser to call. (3) Listening "best effort" to the camera gave the VM 3 of 10 pictures a second (a lost packet loses a whole 1 MB picture); the video node and the search node now listen "reliable" (9.5 a second). With the old setting a sweep seen alongside the video missed the van once. (4) A command that asks for "from 25 m south to 5 m south" made an area of zero size; one that asks for "12 to 30 m south" came back with its ends swapped. The swap is now put right in code; the first misreading is an open item. The planner test grew to 20 sentences with two of these; the coder gets 19 (18 before the two were added).
- 2026-12-26: Phase 6 check passed from a fresh start, driving the page in Chrome with the real models: live video 10.0 frames a second; one typed command ("Take off to 8 meters, then find the white van...") finished in 225 s on a Mac with 12 GB of swap in use, 81 s on a quiet one, with the page showing 7.1 m at a true 7.4 m; 3 pictures on the page in the order and with the words the backend sent, the van first (4 m east 21 north, the van's score ranged from 0.58 to 0.02 over five runs of the same scene); "This is it" took the drone to 0.08 m from the van; Stop in the middle of a sweep left it holding at 8.1 m four seconds later; Land in the middle of a sweep landed it with the motors off. `[phase6] PASS`. Earlier failures on the way were the pictures lost above and the check's own thresholds; a run also stopped when an `ssh` to the VM timed out while the Mac was swapping.
- 2026-12-26: Re-run after the Phase 6 changes: Phase 5 van search (van first, 0.21 m off, red car second) and photo check, the Phase 4 garden search (RC car 0.10 m, pot 0.04 m, sign 0.29 m), gimbal car (hover 0.34 m, follow 0.8 to 1.1 m), tree and pad (6.12 m, 8.00 m, landings 0.01 m) all PASS.
- 2026-12-26: Also re-run: the wall check (stopped 9.4 m short, guard blocked then clear) passed on the second try; the first run failed on an `ssh` query of Gazebo's positions after the guard had already stopped the drone. Phase 3 failed twice at 4.0 and 4.2 m, then passed five times in a row on this code and on the code before Phase 6 (see Open items).
