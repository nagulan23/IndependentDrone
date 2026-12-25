# Progress

A phase is done only when its self-check passes. These phases follow the task plan, not the numbering in `Documents/`.

| Phase | Scope | Self-check | Status |
| :-- | :-- | :-- | :-- |
| 1 | PX4 SITL, MicroXRCEAgent, ROS 2 odometry subscriber | `simulation/phase1_check.sh` | Done (2026-12-25) |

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
