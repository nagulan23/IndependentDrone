# Interface contract

Status: **verified** = observed running, **code** = read from this repo, **expected** = documented default, not yet observed.

## Hosts and ports
VM: `192.168.64.3` (`ssh drone-vm`). Mac on the UTM network: `192.168.64.1`.

| Service | Host | Port | Status |
| :-- | :-- | :-- | :-- |
| React frontend | Mac | TCP 3000 | expected |
| Backend HTTP + WebSocket | Mac | TCP 4000 | code |
| MicroXRCEAgent | VM only | UDP 8888 | verified |
| MAVLink API (backend) | VM -> Mac | UDP 14540 | expected |
| MAVLink ground station | VM -> Mac | UDP 14550 | expected |

## ROS 2 topics (VM)
| Topic | Type | Status |
| :-- | :-- | :-- |
| `/fmu/out/vehicle_odometry` | `px4_msgs/msg/VehicleOdometry` | verified |
| `/camera/image_raw` | `sensor_msgs/msg/Image` | code |
| `/companion/tree_measurement` | `std_msgs/msg/String` (JSON) | code |

Subscribe to `/fmu/out/*` with best-effort QoS. Odometry position is in metres; in the NED frame, altitude is `-z`. `timestamp` is in microseconds.

## Simulation setting
`NAV_DLL_ACT` is set to 0 by `phase2_check.sh`. PX4 SITL otherwise refuses to arm with "No connection to the GCS". It is saved in the VM's PX4 parameters, so it persists. Real hardware must not use it.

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
On connect the server sends `{"type":"CONNECTED","message":"..."}`. `GET /api/drone/telemetry` returns `data` alone.
`batteryRemainingPercent` and `flightMode` are constants today; nothing updates them.

## Commands (HTTP, JSON; status: code)
| Endpoint | Body |
| :-- | :-- |
| `GET /api/health` | none |
| `POST /api/drone/connect` | none |
| `POST /api/drone/takeoff` | `{"altitude": 5}` |
| `POST /api/drone/land` | none |
| `POST /api/drone/fly-to` | `{"latitude": 0, "longitude": 0, "altitude": 5, "yaw": 0}` |
| `POST /api/ai/dispatch` | `{"prompt": "Take off to 10 meters"}` |

AI tool calls: `{"actions":[{"tool":"takeoff","args":{"altitude":5}}]}`
Tools: `takeoff(altitude)`, `land()`, `flyTo(latitude, longitude, altitude)`, `measureTarget(target_object)`.

## Known gaps (backend phase, not Phase 1)
- `llm.js` imports `node-fetch`, which is not a declared dependency.
- `fly-to` calls `flyToLocation`, which `DroneController` does not define.
- AI dispatch ignores `flyTo` and returns a fixed height for `measureTarget`.
- PX4 SITL is expected to send MAVLink to localhost by default, so reaching the Mac needs PX4-side configuration.
