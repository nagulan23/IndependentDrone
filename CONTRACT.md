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
| Companion vision results | VM | TCP 8090 (HTTP) | verified |
| Landing pad results | VM | TCP 8091 (HTTP) | verified |
| Red car results | VM | TCP 8092 (HTTP) | verified |
| Obstacle guard state | VM | TCP 8093 (HTTP) | verified |
| Area search | VM | TCP 8094 (HTTP) | verified |
| Landing target, companion -> PX4 | VM only | UDP 14580 (MAVLink 2) | verified |

## ROS 2 topics (VM)
| Topic | Type | Status |
| :-- | :-- | :-- |
| `/fmu/out/vehicle_odometry` | `px4_msgs/msg/VehicleOdometry` | verified |
| `/camera/image_raw` | `sensor_msgs/msg/Image` | verified |
| `/camera/camera_info` | `sensor_msgs/msg/CameraInfo` | verified |
| `/down_camera/image_raw`, `/down_camera/camera_info` | `sensor_msgs/msg/Image`, `CameraInfo` | verified |
| `/companion/landing_pad` | `std_msgs/msg/String` (JSON) | verified |
| `/fmu/out/gimbal_device_attitude_status` | `px4_msgs/msg/GimbalDeviceAttitudeStatus` (earth-frame quaternion, NED) | verified |
| `/lidar/scan` | `sensor_msgs/msg/LaserScan` (270 degrees, 0.1 to 30 m, nose = 0, counter-clockwise) | verified (simulated) |
| `/companion/guard` | `std_msgs/msg/String` (JSON) | verified |
| `/companion/car` | `std_msgs/msg/String` (JSON) | verified |
| `/companion/tree_measurement` | `std_msgs/msg/String` (JSON) | verified |
| `/companion/image_annotated` | `sensor_msgs/msg/Image` (bgr8, box and height drawn) | verified |

Subscribe to `/fmu/out/*` with best-effort QoS. Odometry position is in metres; in the NED frame, altitude is `-z`. `timestamp` is in microseconds.

## Camera and tree measurement (Phase 4)
The camera topics exist only when the simulation is started with `CAMERA=1`. The camera is 640x480 at 10 Hz, facing forward. `ros_gz_bridge` maps Gazebo `/companion/camera/*` to ROS 2 `/camera/*`.

The vision node finds the green-and-brown tree, then uses the drone's altitude and attitude to get distance (where the ray to the trunk's base meets the ground) and height. It assumes flat ground and an upright tree fully in view, with the camera at least 2 m up. It learns ground level while landed, so start it before takeoff.

Result, on `/companion/tree_measurement` and `GET http://192.168.64.3:8090/measurement` (HTTP adds `age_ms`):
```json
{
  "detected": true, "stable": true, "target_type": "tree",
  "estimated_height_meters": 6.0, "distance_meters": 15.0,
  "confidence": 0.95, "samples": 15, "reason": null,
  "frame_size": {"width": 640, "height": 480},
  "bounding_box": {"x": 0, "y": 0, "width": 0, "height": 0}
}
```
The height is the median of the last 15 frames; `stable` means all 15 agree within 0.5 m. When nothing can be measured, `detected` is false, the height is null, `reason` says why, and `bounding_box` is absent. `GET /frame.jpg` returns the annotated frame. Port 8090 is read-only, with no authentication, for the VM network only.

## Precision landing (Phase 4)
The pad is a 0.5 m ArUco marker (`DICT_4X4_50`, id 0). A second camera, 640x480 at 10 Hz, faces straight down with the top of the picture toward the nose. The `landing_pad` node finds the marker and sends its position to PX4 as `LANDING_TARGET` (local NED frame). The node never commands the drone. The backend checks that the pad is in view, then switches PX4 to its precision landing mode. With no pad in view the request fails and the drone keeps hovering.

`/companion/landing_pad` and `GET http://192.168.64.3:8091/pad` (HTTP adds `age_ms`); offsets are from the drone, and null when the pad is not seen:
```json
{"detected": true, "north_meters": 2.0, "east_meters": 1.5, "height_meters": 5.0}
```
`GET /frame.jpg` on port 8091 returns the downward frame. `simulation/phase4_pad.sh [east north]` moves the pad.

## Gimbal and red car (Phase 4)
The camera on `/camera/image_raw` is on a two-axis gimbal (airframe 4019, `x500_companion`), mounted 0.12 m ahead of the centre. PX4 listens to MAVLink gimbal protocol v2. The first time the backend points the gimbal, it takes control with `DO_GIMBAL_MANAGER_CONFIGURE` (sender 255/190); then `DO_GIMBAL_MANAGER_PITCHYAW` sets pitch (negative looks down) and yaw (degrees from the nose). Before taking control, PX4 answers DENIED.

The `car_tracker` node finds the largest red blob (hue wraps around 0), turns its pixel into a line of sight with the gimbal's measured attitude, and meets that line with the car's mid-height. `GET http://192.168.64.3:8092/car` (and `/companion/car`, `GET /frame.jpg`); offsets are from the drone's centre, and null when no car is seen. A blue car is ignored.
`{"detected":true,"stable":true,"north_meters":5.0,"east_meters":-11.6,"distance_meters":12.6,"gimbal_pitch_degrees":-19.1,"gimbal_yaw_degrees":-157.3,"reason":null,"age_ms":90}`

The backend searches by panning the gimbal (the nose does not turn while it looks), then flies to the car with `DO_REPOSITION`, aiming 2 s ahead of a moving car. It looks straight down once within 3 m. Note: PX4 turns the nose toward its destination when repositioning, so the heading does change in flight. `simulation/phase4_car.sh [east north]` places the red car (default 12 m west, 5 m north) and a blue decoy; `--drive ve vn [s]` drives it, `--truth` prints true positions.

## Obstacle guard (Phase 4 extension: general-purpose search, step 1)
The `obstacle_guard` node reads `/lidar/scan` and PX4's velocity. When something lies inside the drone's stopping distance in the direction it is moving (3 m + 1 s of travel + v^2 / 2*2 m/s^2, within +-35 degrees), it takes over: PX4 Offboard mode with a zero-velocity command, then Hold once the drone is still. It overrides any plan and never plans a way round. Hovering next to an obstacle is allowed; only movement toward it is stopped. Tunable with the ROS parameters `clearance_meters`, `reaction_seconds`, `deceleration`, `cone_degrees`.
`GET http://192.168.64.3:8093/guard` and `GET /api/drone/safety` (backend):
`{"state":"blocked","nearest_meters":null,"speed":0.0,"stopping":false,"blocked":{"obstacle_meters":12.1,"speed":4.5,"north":0.0,"east":-49.8},"stop_distance_meters":3.0,"age_ms":50}`
`state` is `clear`, `blocked` (a stop is on record until the drone is 8 m from where it stopped) or `waiting for the lidar`. The backend's plan runner is expected to treat `blocked` as the plan's "blocked" event.

PX4 takes companion commands on versioned topics: publish `VehicleCommand` to `/fmu/in/vehicle_command_v1`, not `/fmu/in/vehicle_command` (nobody listens on it, and nothing says so). PX4's own collision prevention works only in manual flight, not for plans.

The simulation's Gazebo lidar needs the Ogre 2 renderer, which crashes on the VM, so `sim_lidar_node` computes the scan from the boxes, ellipsoids and cylinders in the world (cars, tree, wall; not meshes), at the drone's height. A real drone publishes a real lidar on `/lidar/scan` and nothing else changes. `simulation/phase4_wall.sh [east north]` places a wall, `--remove` removes it.

## Area search (Phase 4 extension: general-purpose search, step 2)
The ground gives a colour and a rectangle; the drone flies the sweep itself and reports candidates. The `search` node needs a flying drone, and a gimbal pointing straight down (the backend does that first). Colours: red, orange, yellow, green, blue (a table in `target_detection.py`; adding one is one row). The sweep is a lawn-mower pattern with 30 % overlap between lanes, lane width from the camera's field of view and the height. Each sighting is placed on the ground with the gimbal's measured attitude and merged with others within 1.5 m; a candidate needs at least 2 sightings and keeps its best frame, with a box drawn on it. A stop by the obstacle guard ends the search as `blocked`; the candidates found so far are kept.
`POST http://192.168.64.3:8094/search/start` `{"colour":"red","area":{"north_min":15,"north_max":35,"east_min":-5,"east_max":25},"altitude":6,"look":"down","pitch_deg":35}` (metres north and east of home; optional `overlap`, `speed`), `POST /search/stop`, `GET /search` (`state` is `idle`, `searching`, `finished`, `blocked`, `failed` or `stopped`, with `reason`, `waypoint` and `waypoints`), `GET /candidates`, `GET /candidates/<id>.jpg`.
`{"candidates":[{"id":2,"north_meters":27.14,"east_meters":12.0,"latitude":47.39821,"longitude":8.54633,"sightings":19,"frame":"/candidates/2.jpg"}]}`
`look` says how the camera is pointed (the backend moves the gimbal, the node only reads where it points): `down` (default; small things on open ground, exact positions), `forward` (tilted `pitch_deg` below the horizon, 15 to 60; sees the sides of upright things, wider lanes) or `wiper` (forward, swinging 35 degrees left and right every 4 s at 25 deg/s). Tilted views aim at 0.5 m above the ground (`object_height` overrides), ignore sightings farther than 18 m, and merge sightings within 2.5 m, so their positions are rougher (within about 0.3 m in the garden check, but expect more in the field). Lanes use the width seen at the middle of the picture, at most 10 m ahead. The wide camera (114 degrees) also sees upright things from the side when looking down, so `down` is not blind to them; tilting mainly covers more ground per lane and works at a distance.
The node listens to the camera only while searching: an idle listener slowed the car tracker. `simulation/phase4_garden.sh [east north]` places a red RC car (default 12 east, 27 north), a red flower pot and a blue toy car; `--truth` and `--remove`.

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
| `POST /api/drone/land-on-pad` | none |
| `GET /api/drone/safety` | none |
| `POST /api/drone/search` | `{"colour": "red", "area": {"north_min": 15, "north_max": 35, "east_min": -5, "east_max": 25}, "altitude": 6, "look": "down", "pitch_deg": 35}` (`look`, `pitch_deg` optional) |
| `GET /api/drone/search/candidates` | none |
| `GET /api/drone/search/candidates/:id/frame` | none (JPEG) |
| `POST /api/drone/search/confirm` | `{"id": 2, "altitude": 6}` |
| `POST /api/drone/gimbal` | `{"pitch": -30, "yaw": 0}` |
| `POST /api/drone/hover-over-car` | `{"altitude": 5, "followSeconds": 0}` (both optional) |
| `POST /api/drone/measure` | `{"target": "tree"}` (optional) |
| `POST /api/ai/dispatch` (alias `/api/drone/dispatch`) | `{"prompt": "Take off to 10 meters"}` |

AI tool calls: `{"actions":[{"tool":"takeoff","args":{"altitude":5}}]}`
Tools: `takeoff(altitude)`, `land()`, `flyTo(latitude, longitude, altitude)`, `measureTarget(target_object)`, `hoverOverCar(followSeconds)`, `searchArea(colour, area, altitude)`, `landOnPad()`, `returnToLaunch()`.

A measurement waits for any climb to finish, then returns `{"status":"TARGET_MEASURED","target":"tree","estimatedHeightMeters":6.0,"distanceMeters":15.0,"confidence":0.95}`. If there is no stable result in 15 s, the request fails with HTTP 500 and the reason. `COMPANION_URL` overrides the vision node's address.

A pad landing returns `{"status":"PAD_LANDING_INITIATED","padNorthMeters":2.0,"padEastMeters":1.5}`, or HTTP 500 with the reason.

A car hover returns `{"status":"HOVERING_OVER_CAR","offsetMeters":0.2,"altitude":5}` once within 0.4 m of the car, looking straight down, and after `followSeconds` of following. It fails with HTTP 500 and "No red car found" or "Lost the red car".

A search returns `{"status":"SEARCH_FINISHED","colour":"red","candidates":[...]}` (or `SEARCH_BLOCKED` with a `reason`) once the sweep ends; it fails with HTTP 500 if the sweep fails or does not end in 240 s. A confirm returns `{"status":"GOING_TO_CANDIDATE",...}` straight away.

## Known gaps
- Search finds things by colour only (or a marker, not yet wired in). It cannot tell a red RC car from a red flower pot: that is the operator's job, from the frames. Looking down misses things under trees or roofs, and tilted views give rougher positions; there is no verify pass that flies up close to each candidate, and no open-vocabulary detector yet.
- A search needs the drone airborne and the area free of obstacles at the flying height; the obstacle guard stops the search rather than steering round.
- The simulated lidar sees only boxes, ellipsoids and cylinders at the drone's own height: a low obstacle under the drone, or a mesh, is invisible to it. The guard stops the drone but does not steer round the obstacle.
- The guard watches only horizontal movement toward an obstacle; climbing and descending are not checked.
- The car is found by colour only: any other red object would be followed. It must be on flat ground and no faster than about 5 m/s.
- The gimbal is controlled from the ground at about 2 Hz; a faster loop on the companion would hold a fast car more tightly.
- The landing gear hides parts of the downward camera's view, so a pad directly behind a leg may not be seen.
- Only trees can be measured: `target_object` is echoed back, not used to choose what to look for.
- The dashboard still shows a hardcoded 12.4 m; it does not read the real result yet.
- `fly-to` is covered by the car chase only; the `flyTo` AI tool has no check of its own.
- The React dashboard in `frontend/` came from the VM and has not been built or run here.
- The Mac address `192.168.64.1` is assumed to stay fixed on the UTM network.
