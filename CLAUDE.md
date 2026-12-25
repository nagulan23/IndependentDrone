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
- Always set `HEADLESS=1` for PX4 and Gazebo.
- Read logs with `tail -n 50 /tmp/<name>.log`, never `tail -f`.
- Long builds follow the same tmux rule.
- Stop only sessions you started, by name.

## Phase 1 commands (on `drone-vm`, from `~/IndependentDrone`)
- Build: `simulation/phase1_build.sh`
- Start / stop: `simulation/phase1_up.sh` / `simulation/phase1_down.sh`
- Self-check: `simulation/phase1_check.sh`
- tmux sessions: `px4`, `xrce_agent`, `odometry`

## Verification gate
- Every phase has an automated self-check bounded by `timeout` that exits non-zero on failure.
- Mark a phase done in `docs/progress.md` only after its self-check passes, and record the date and output.
- Do not start the next phase until the current one passes and the user agrees.
- When an interface changes, update `CONTRACT.md` in the same change.
