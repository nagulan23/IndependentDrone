# IndependentDrone

Source of truth: `Documents/` (architecture and stack; do not redesign), `CONTRACT.md` (ports, schemas), `docs/progress.md` (phase status).

## Two machines
| Where | Runs | Path |
| :-- | :-- | :-- |
| Mac (this machine) | `frontend/` (React), `backend/` (Node.js) | this repo |
| `drone-vm` (192.168.64.3, `droneuser`, Ubuntu 22.04 ARM64) | PX4 SITL, Gazebo, MicroXRCEAgent, ROS 2 Humble | `~/IndependentDrone` |

- Edit on the Mac, then deploy. Do not edit the VM copy.
- Preview a deploy: `scripts/deploy.sh`. Apply it: `scripts/deploy.sh --apply`. It uses rsync, never deletes VM files, and skips `backend/` and `frontend/`.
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

## Phase 1 commands (on `drone-vm`, from `~/IndependentDrone`)
- Build: `simulation/phase1_build.sh`
- Start / stop: `simulation/phase1_up.sh` / `simulation/phase1_down.sh`. Add `GUI=1` to the start command to see Gazebo in the VM desktop (UTM window).
- Self-checks: `simulation/phase1_check.sh` (odometry), `simulation/phase2_check.sh` (takeoff and land; start the sim first)
- Phase 3 (Mac): `scripts/phase3_check.sh` starts the sim if needed, links PX4 to this Mac (`simulation/phase3_link.sh`), and runs `backend/src/test_drone.js`. Run the backend itself with `cd backend && npm run dev > /tmp/backend.log 2>&1 &` (no tmux on the Mac).
- tmux sessions: `px4`, `xrce_agent`, `odometry`, `gz_gui` (GUI only)

## Verification gate
- Every phase has an automated self-check bounded by `timeout` that exits non-zero on failure.
- Mark a phase done in `docs/progress.md` only after its self-check passes, and record the date and output.
- Do not start the next phase until the current one passes and the user agrees.
- When an interface changes, update `CONTRACT.md` in the same change.
