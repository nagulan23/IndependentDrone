# Interface contract

Status: **verified** = observed running, **code** = read from this repo, **expected** = documented default, not yet observed.

## Hosts and ports
VM: `192.168.64.3` (`ssh drone-vm`). Mac on the UTM network: `192.168.64.1`.

| Service | Host | Port | Status |
| :-- | :-- | :-- | :-- |
| React frontend | Mac | TCP 3000 | expected |
| Backend HTTP + WebSocket | Mac | TCP 4000 | code |
| MicroXRCEAgent | VM only | UDP 8888 | verified |
| MAVLink ground-station link | VM (src 14591) -> Mac | UDP 14550 | verified |

## ROS 2 topics (VM)
| Topic | Type | Status |
| :-- | :-- | :-- |
| `/fmu/out/vehicle_odometry` | `px4_msgs/msg/VehicleOdometry` | verified |
| `/camera/image_raw` | `sensor_msgs/msg/Image` | code |
| `/companion/tree_measurement` | `std_msgs/msg/String` (JSON) | code |

Subscribe to `/fmu/out/*` with best-effort QoS. Odometry position is in metres; in the NED frame, altitude is `-z`. `timestamp` is in microseconds.

## MAVLink link
PX4 sends from `drone-vm` UDP 14591 to the Mac, started by `simulation/phase3_link.sh` (default Mac address `192.168.64.1`). The backend replies to the address PX4 sends from, and sends a ground-station heartbeat (system 255) once a second, which satisfies PX4's "connection to the GCS" arming check. The backend takes off by arming, then `MAV_CMD_NAV_TAKEOFF`; lands with `NAV_LAND`; flies with `DO_REPOSITION`.

## Simulation setting
`phase2_check.sh` sets `NAV_DLL_ACT` to 0, because it runs with no ground station. This is saved in the VM's PX4 parameters, so it persists; Phase 3 ran with it restored to the default 2. Real hardware must not use 0.

## Telemetry (WebSocket, every 500 ms; status: code)
```json
{
  "type": "TELEMETRY_UPDATE",
  "data": {
    "latitude": 0, "longitude": 0, "relativeAltitudeMeters": 0,
    "batteryRemainingPercent": 100, "flightMode": "HOLD", "isArmed": false
  },
  "timestamp": 0
}
```
On connect the server sends `{"type":"CONNECTED","message":"..."}`. `GET /api/drone/telemetry` returns `data` plus `"connected": true|false`.
`flightMode` is PX4's mode name (HOLD, TAKEOFF, LAND, RTL, ...). `batteryRemainingPercent` is null until PX4 reports it.

## Commands (HTTP, JSON; status: code)
| Endpoint | Body |
| :-- | :-- |
| `GET /api/health` | none |
| `POST /api/drone/connect` | none |
| `POST /api/drone/takeoff` | `{"altitude": 5}` |
| `POST /api/drone/land` | none |
| `POST /api/drone/fly-to` | `{"latitude": 0, "longitude": 0, "altitude": 5, "yaw": 0}` |
| `POST /api/drone/rtl` | none |
| `POST /api/ai/dispatch` (alias `/api/drone/dispatch`) | `{"prompt": "Take off to 10 meters"}` |

AI tool calls: `{"actions":[{"tool":"takeoff","args":{"altitude":5}}]}`
Tools: `takeoff(altitude)`, `land()`, `flyTo(latitude, longitude, altitude)`, `measureTarget(target_object)`.

## Known gaps (backend phase, not Phase 1)
- `measureTarget` still returns a fixed height (12.4 m); the real measurement is the camera phase.
- `fly-to` and the `flyTo` AI tool are implemented but not covered by the self-check.
- The React dashboard in `frontend/` came from the VM and has not been built or run here.
- The Mac address `192.168.64.1` is assumed to stay fixed on the UTM network.
