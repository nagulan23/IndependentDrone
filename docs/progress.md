# Progress

A phase is done only when its self-check passes. These phases follow the task plan, not the numbering in `Documents/`.

| Phase | Scope | Self-check | Status |
| :-- | :-- | :-- | :-- |
| 1 | PX4 SITL, MicroXRCEAgent, ROS 2 odometry subscriber | `simulation/phase1_check.sh` | Done (2026-12-25) |
| 2 | Takeoff, climb and land in PX4 SITL; optional Gazebo GUI | `simulation/phase2_check.sh` | Done (2026-12-25) |
| 3 | Mac backend is the ground station: telemetry, takeoff, land over the network | `scripts/phase3_check.sh` | Done (2026-12-25) |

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
