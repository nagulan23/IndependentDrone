# Interface contract

Status: **verified** = observed running, **code** = read from this repo, **expected** = documented default, not yet observed, **designed** = agreed in section 5 of `docs/ARCHITECTURE_AND_SETUP.md`, not built.

Messages marked verified and the agent layer are also code: pydantic models in `contracts/src/contracts/` (`gateway.py`, `companion.py`, `agent.py`), exported as JSON schemas to `contracts/schemas.json`. A change here is made there in the same change; a test fails when the schemas are stale.

## Hosts and ports
VM: `192.168.64.3` (`ssh drone-vm`). Mac on the UTM network: `192.168.64.1`.

| Service | Host | Port | Status |
| :-- | :-- | :-- | :-- |
| React dashboard (forwards `/api` and `/ws` to the backend) | Mac | TCP 3000 | verified |
| Backend HTTP + WebSocket | Mac | TCP 4000 | verified |
| Ollama (language and vision models) | Mac | TCP 11434 | verified |
| MicroXRCEAgent | VM only | UDP 8888 | verified |
| MAVLink ground-station link | VM (src 14591) -> Mac | UDP 14550 | verified |
| Companion vision results | VM | TCP 8090 (HTTP) | verified |
| Landing pad results | VM | TCP 8091 (HTTP) | verified |
| Red car results | VM | TCP 8092 (HTTP) | verified |
| Guard state (from the safety supervisor) | VM | TCP 8093 (HTTP) | verified |
| Area search | VM | TCP 8094 (HTTP) | verified |
| Drone service | VM | TCP 8100 (HTTP) | verified |
| Safety supervisor | VM | TCP 8101 (HTTP) | verified |
| Live video: set-up | VM | TCP 8095 (HTTP) | verified |
| Live video: pictures (WebRTC) | VM -> browser | UDP, port chosen per viewer | verified |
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
| `/camera/depth` | `sensor_msgs/msg/Image` (`32FC1`, metres along the camera's axis, same size, view and time stamp as `/camera/image_raw`) | verified |
| `/lidar/points` | `sensor_msgs/msg/PointCloud2` (31 rings of 271 rays, 270 by 60 degrees, forward, left and up from the lidar, leaning with the drone) | verified (simulated) |
| `/lidar/scan` | `sensor_msgs/msg/LaserScan` (270 degrees, one range per degree, 0.1 to 30 m, nose = 0, counter-clockwise, level) | verified (simulated) |
| `/companion/guard` | `std_msgs/msg/String` (JSON) | verified |
| `/companion/car` | `std_msgs/msg/String` (JSON) | verified |
| `/companion/tree_measurement` | `std_msgs/msg/String` (JSON) | verified |
| `/companion/image_annotated` | `sensor_msgs/msg/Image` (bgr8, box and height drawn) | verified |

Subscribe to `/fmu/out/*` with best-effort QoS. Subscribe to the camera pictures with reliable QoS and depth 1 (`PICTURES` in `drone_companion/pictures.py`); best effort loses most of them. Every ROS 2 process must run with `FASTRTPS_DEFAULT_PROFILES_FILE` set to `simulation/fastdds.xml`, as `simulation/phase1_env.sh` does; without it pictures arrive in bursts, once a second. Odometry position is in metres; in the NED frame, altitude is `-z`. `timestamp` is in microseconds.

## Camera and tree measurement (Phase 4)
The camera topics exist only when the simulation is started with `CAMERA=1`. The camera is 1280x720 at 10 Hz and sees 60 degrees across, 36 up and down, facing forward. `ros_gz_bridge` maps Gazebo `/companion/camera/*` to ROS 2 `/camera/*`.

`/camera/depth` (phase 13) comes from a depth camera in the same place, so pixel for pixel it belongs to the picture with the same time stamp; use `/camera/camera_info` for both. It reaches from 0.1 to 30 m: `inf` is nothing within 30 m, `-inf` something closer than 0.1 m. Gazebo draws depth with a near clip of 0.1 mm whatever the model file says, which puts the ground over the lower part of what stands on it; `phase1_up.sh` loads `simulation/depth_clip.cc` into the simulation to correct it.

The vision node finds the green-and-brown tree, then uses the drone's altitude and attitude to get distance (where the ray to the trunk's base meets the ground) and height. It assumes flat ground and an upright tree fully in view, with the camera at least 2 m up. It learns ground level while landed, so start it before takeoff.

Result, on `/companion/tree_measurement` and `GET http://192.168.64.3:8090/measurement` (HTTP adds `age_ms`):
```json
{
  "detected": true, "stable": true, "target_type": "tree",
  "estimated_height_meters": 6.0, "distance_meters": 15.0,
  "confidence": 0.95, "samples": 15, "reason": null,
  "frame_size": {"width": 1280, "height": 720},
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

## Safety supervisor and guard state (Phases 4 and 12)
The `supervisor` process holds the limits of `simulation/worlds/companion.limits.json` 20 times a second, whoever commands the drone: the backend, the search node or the drone service. When the drone could no longer stop inside a limit it takes over: PX4 Offboard mode, brake, back inside if needed, then Hold. It never plans a way round. It keeps a margin inside each limit (1.5 m to the geofence and the home radius, 1 m to the height limit, 0.3 m to the lowest height), because PX4's position can be a few decimetres wrong. Takeoff, landing and return may be below the lowest height.
- **Obstacles** (from `/lidar/scan`). A flight commanded elsewhere stops when something lies inside its stopping distance in the direction it moves (3 m + 1 s of travel + v^2 / 2*2 m/s^2, within +-35 degrees); a flight of the drone service slows to `speed_near_mps` within `near_m` and stops before `obstacle_stop_m`. Hovering next to an obstacle is allowed.
- **Going home** (PX4's return, then landing): when the battery reaches the points needed to get home plus `battery_reserve_points`, after `mission_time_s` in the air, or when the Mac has been silent for `link_silence_s` during a flight of the drone service. For battery and time only a landing is accepted instead; anything else is overridden. If something blocks the way home the drone climbs 4 m at a time, within the height limit, and goes on.
- **PX4's own backstops** (`simulation/phase1_env.sh`): 35 m height and 90 m distance, 4.7 m/s (PX4 overshoots its maximum a little, and the limit is 5), 18 min, return when the supervisor's setpoints stop, and return when the backend's heartbeats stop (5 s, then 5 s of hovering).

`GET http://192.168.64.3:8093/guard`, the topic `/companion/guard` and `GET /api/drone/safety` (backend):
`{"state":"blocked","nearest_meters":null,"speed":0.0,"stopping":false,"blocked":{"obstacle_meters":12.1,"speed":4.5,"north":0.0,"east":-49.8,"reason":"obstacle"},"stop_distance_meters":3.0,"age_ms":50}`
`state` is `clear`, `blocked` (a stop is on record until the drone is 8 m from where it stopped) or `waiting for the lidar`. `reason` is `obstacle`, `height limit`, `lowest height`, `distance from home`, `geofence` or `speed limit`; `obstacle_meters` is null unless it was an obstacle. `nearest_meters` is the nearest thing in any direction. A stop ends a sweep as `blocked`.

PX4 takes companion commands on versioned topics: publish `VehicleCommand` to `/fmu/in/vehicle_command_v1`, not `/fmu/in/vehicle_command` (nobody listens on it, and nothing says so). PX4's own collision prevention works only in manual flight, not for plans.

The simulation's lidar is Gazebo's CPU lidar (`/lidar/points`, 10 Hz). It asks the physics engine, not the renderer, so it sees collision shapes, meshes included, and **nothing that has only a visual**: everything put into a world needs a `<collision>`. Its mesh needs normals (without them Gazebo crashes) and faces that point outward, and an `<ellipsoid>` must be the mesh `model://ball` scaled: on some rays the far side of an ellipsoid, or of an inside-out mesh, is reported. `sim_lidar_node` makes `/lidar/scan` from the points: it undoes the drone's lean and keeps the nearest thing within 0.5 m above or below the drone, by horizontal distance. Things within 0.3 m of the ground, plus 5 cm for each metre of distance, are left out, so the ground is never an obstacle. On a real drone a real lidar publishes `/lidar/points` and nothing else changes. `simulation/phase4_wall.sh [east north]` places a wall, `--remove` removes it.

A texture belongs in the mesh file's own `.mtl` (`map_Kd`), not in the SDF `<material>`: with that, Ogre 1 draws the surface as if it were see-through. Gazebo keeps a mesh by its file name, so a changed one shows only after the simulation restarts.

## Area search (Phase 4)
The ground gives a colour and a rectangle; the drone flies the sweep itself and reports candidates. The `search` node needs a flying drone, and a gimbal pointing straight down (the backend does that first). Colours: red, orange, yellow, green, blue (a table in `target_detection.py`; adding one is one row), or `any`: whatever stands out from the ground's own colour (see Phase 5). The sweep is a lawn-mower pattern with 30 % overlap between lanes, lane width from the camera's field of view and the height. Each sighting is placed on the ground with the gimbal's measured attitude and merged with others within 1.5 m; a candidate needs at least 2 sightings and keeps its best frame, with a box drawn on it. A stop by the obstacle guard ends the search as `blocked`; the candidates found so far are kept.
`POST http://192.168.64.3:8094/search/start` `{"colour":"red","area":{"north_min":15,"north_max":35,"east_min":-5,"east_max":25},"altitude":6,"look":"down","pitch_deg":35}` (metres north and east of home; optional `overlap`, `speed`), `POST /search/stop` (hovers where it is; with `{"hold":false}` it only ends the sweep, for a caller about to command the drone itself), `GET /search` (`state` is `idle`, `searching`, `finished`, `blocked`, `failed` or `stopped`, with `reason`, `waypoint`, `waypoints` and `pictures`, the number looked at in this sweep), `GET /candidates`, `GET /candidates/<id>.jpg` (whole frame, candidate marked), `GET /candidates/<id>/crop.jpg` (448x448, the candidate cut out and enlarged, nothing drawn on it).
`{"candidates":[{"id":2,"north_meters":27.14,"east_meters":12.0,"latitude":47.39821,"longitude":8.54633,"sightings":19,"frame":"/candidates/2.jpg","crop":"/candidates/2/crop.jpg"}]}`
`look` says how the camera is pointed (the backend moves the gimbal, the node only reads where it points): `down` (default; small things on open ground, exact positions), `forward` (tilted `pitch_deg` below the horizon, 15 to 60; sees the sides of upright things, wider lanes) or `wiper` (forward, swinging 35 degrees left and right every 4 s at 25 deg/s). Tilted views aim at 0.5 m above the ground (`object_height` overrides), ignore sightings farther than 18 m, and merge sightings within 2.5 m, so their positions are rougher (within about 0.3 m in the garden check, but expect more in the field). Lanes use the width seen at the middle of the picture, at most 10 m ahead. The camera sees 60 degrees across, so looking down it sees upright things from the side only near the picture's edge; tilting shows their sides, covers more ground per lane and works at a distance.
The node listens to the camera only while searching: an idle listener slowed the car tracker. `simulation/phase4_garden.sh [east north]` places a red RC car (default 12 east, 27 north), a red flower pot and a blue toy car; `--truth` and `--remove`.

## Ground vision and LLM (Phase 5)
Both models run in Ollama on the Mac. `OLLAMA_HOST`, `VISION_MODEL`, `OLLAMA_MODEL` (planner) and `OLLAMA_FALLBACK_MODEL` override the defaults in `vision.py` and `planner.py`. Boxes from `qwen3-vl` are on a 0 to 1000 grid and from `qwen2.5vl` in pixels; the backend returns pixels of the original picture either way. A model that thinks first (`qwen3-vl:8b`, the thinking version) cannot answer in one word and is not usable here.

`POST /api/vision/ask` `{"image":"<base64 JPEG or PNG>","question":"Is there an open door?","box":true}` (at most 15 MB; `box` optional, default true):
`{"answer":"yes","confidence":0.74,"likelihood":0.74,"box":{"x":287,"y":231,"width":128,"height":106},"model":"qwen3-vl:8b-instruct"}`
`answer` is `yes`, `no` or `unsure`. `confidence` is the probability the model gave to its answer against the opposite one, not a measured accuracy; `likelihood` is the probability of yes. The model is cautious, so compare likelihoods between pictures rather than trust the plain no: a right description can score 0.2 where a wrong one scores 0.00. `box` is in the photo's pixels, asked for only after a yes, and null when there is none. HTTP 400: not a photo, or no question. HTTP 502: Ollama or the model failed.

**Planning.** `qwen2.5-coder:7b` plans (19 of 20 on `checks/planner.py`, the miss being an area given with south and north in one sentence; on the first 18 sentences the vision model got 14 and mistook north for south, so it does not plan). `OLLAMA_FALLBACK_MODEL` is empty by default. The rule-based parser is used only when no model can be reached. A plan with an unknown step or a missing number is refused whole (HTTP 500, "Could not make a safe plan"), never flown in part.

**Ranked search.** A search takes a `target` in words, a `colour`, or both. With a target the drone looks for `any`, or for the colour if it is one the drone knows; then the vision model is asked about each candidate's crop, and the candidates come back likeliest first, each with `"vision":{"verdict":"possible","answer":"no","confidence":0.5752,"likelihood":0.4248}`. `verdict` is `likely` (0.5 or more), `possible` (0.05 to 0.5, or not judged) or `unlikely`; use it rather than `answer`. The limits come from simulator pictures only. A candidate the model could not judge is `unsure`, with an `error`, and stays in the list. After a sweep that ended by itself the drone looks again at the best candidate and at others that are not `unlikely`, three at most, each from three sides 8 m away and 5.5 m up, flying round what is in the way (`gateway/verify.py`, phase 17). Its place is then the middle of all that stands there, `size_m` its length, `views` the number of sides seen, and `vision` the opinion about the closest picture; the drone ends holding its place at the last view. A candidate it could not look at again has no `views` and stays as the sweep saw it. A search by colour alone has no second look. The drone hovers over a candidate only when one is confirmed.

Each keeps the picture that shows it from about 45 degrees, because the model does not recognise a van from its roof.

**The `any` detector** takes the median colour of the ground in view and reports what differs in colour or is clearly brighter. Darker shades of the ground count as shadow. Things cut off by the edge of the picture, or more than 2 m outside the area, are ignored; sightings within 3 m are merged. It needs fairly even ground, such as the simulator's lawn.

`simulation/phase5_objects.sh` places a lawn, a white van (4 east, 21 north), a person (11, 32), a house with a closed and an open door (8, 50) and moves the red car to 17, 24; `--truth`, `--remove`.

## Dashboard, missions and live video (Phase 6)
**One mission at a time.** Everything that flies the drone runs as a mission: a typed command with its steps, or one endpoint call. While one runs, another is refused with HTTP 409. `land`, `rtl` and `stop` are never refused: they end the mission (its own request then answers 409 with the reason), end a sweep the drone is flying, and repeat their command after that, because the sweep's next waypoint could have overridden it. An ended mission cannot send the drone anything more. `stop` puts PX4 in Hold.

**Mission updates.** The WebSocket sends `MISSION_UPDATE` on connecting and on every change; `GET /api/drone/mission` returns the same `data`:
```json
{
  "type": "MISSION_UPDATE",
  "data": {
    "mission": {"id": 3, "prompt": "Take off to 8 meters, then find the white van...", "state": "running", "error": null,
      "startedAt": 0, "endedAt": null,
      "steps": [{"tool": "searchArea", "args": {}, "state": "running", "result": null,
        "progress": {"phase": "sweeping", "waypoint": 2, "waypoints": 6, "seen": 1}}]},
    "search": {"missionId": 3, "startedAt": 0, "target": "white van", "state": "sweeping", "candidates": []}
  },
  "timestamp": 0
}
```
Mission `state`: `planning`, `running`, `done`, `failed` or `stopped`. Step `state`: `waiting`, `running`, `done`, `failed` or `stopped`; `result` is what the endpoint for that step returns. `progress.phase` of a search is `preparing`, `sweeping`, `judging` (then with `judged`, `total` and `candidates`, which gain their `vision` one by one) or `verifying` (with `verified` and `candidates`, which gain `views` and `size_m`). `search` is the last search and stays while other missions follow; its `state` is a phase, then the search's `status`, or `failed` or `stopped`. Both are null until there is one, and are lost when the backend restarts.

**Live video.** The browser sends its WebRTC offer to `POST /api/video/offer` `{"type":"offer","sdp":"...","camera":"gimbal"}` (`gimbal` or `down`; default `gimbal`) and gets `{"type":"answer","sdp":"..."}`. The backend only passes this on to `POST http://192.168.64.3:8095/video/offer`; the video then goes straight from the VM to the browser, so the browser must be able to reach the VM. The browser's own addresses in the offer are ignored: it calls the drone, not the other way round. No outside server is used. At most 2 viewers, each with its own encoder; one more gets an error. A camera is listened to only while somebody watches it. `GET /video` lists the viewers. The pictures are the raw camera pictures, 1280x720 (`gimbal`) or 640x480 (`down`) at up to 10 a second. The node needs `simulation/phase6_build.sh` once; without it everything else still runs.

## MAVLink link
PX4 sends from `drone-vm` UDP 14591 to the Mac, started by `simulation/phase3_link.sh` (default Mac address `192.168.64.1`). The backend replies to the address PX4 sends from, and sends a ground-station heartbeat (system 255) once a second, which satisfies PX4's "connection to the GCS" arming check. The backend takes off by arming, then `MAV_CMD_NAV_TAKEOFF`; lands with `NAV_LAND`; flies with `DO_REPOSITION`.

## Simulation setting
`phase2_check.sh` sets `NAV_DLL_ACT` to 0, because it runs with no ground station. Every start of the simulation sets it back to 2, with PX4's other backstops and a battery that lasts 20 minutes (`simulation/phase1_env.sh`). Real hardware must not use 0.

## Telemetry (WebSocket, every 500 ms; status: verified)
```json
{
  "type": "TELEMETRY_UPDATE",
  "data": {
    "latitude": 0, "longitude": 0, "relativeAltitudeMeters": 0,
    "batteryRemainingPercent": 100, "flightMode": "HOLD", "isArmed": false,
    "groundSpeedMetersPerSecond": 0, "headingDegrees": 91.2, "connected": true
  },
  "timestamp": 0
}
```
On connect the server sends `{"type":"CONNECTED","message":"..."}`. `GET /api/drone/telemetry` returns `data`. While `connected` is false the other values are old. `headingDegrees` is null when unknown.
`flightMode` is PX4's mode name (HOLD, TAKEOFF, LAND, RTL, ...). `batteryRemainingPercent` is null until PX4 reports it.

## Commands (HTTP, JSON; status: verified except `fly-to` with a yaw)
A field left out, or null, takes its default. Errors are `{"error":"..."}`: 400 for a request that makes no sense, 404 for a picture that is gone, 409 while another mission runs or when one was interrupted, 413 for a body over 100 kB (15 MB for a photo), 502 when the VM or Ollama fails, 500 when a step fails. The backend listens on `PORT` (4000) and takes the PX4 link from `MAVSDK_SYSTEM_ADDRESS` (`udp://:14550`).
| Endpoint | Body |
| :-- | :-- |
| `GET /api/health` | none |
| `POST /api/drone/connect` | none |
| `POST /api/drone/takeoff` | `{"altitude": 5}` |
| `POST /api/drone/land` | none |
| `POST /api/drone/stop` | none |
| `POST /api/drone/fly-to` | `{"latitude": 0, "longitude": 0, "altitude": 5, "yaw": 0}` |
| `POST /api/drone/rtl` | none |
| `POST /api/drone/land-on-pad` | none |
| `GET /api/drone/safety` | none |
| `GET /api/drone/mission` | none |
| `POST /api/video/offer` | `{"type": "offer", "sdp": "...", "camera": "gimbal"}` |
| `POST /api/vision/ask` | `{"image": "<base64>", "question": "Is there an open door?", "box": true}` |
| `POST /api/drone/search` | `{"target": "white van", "colour": "red", "area": {"north_min": 15, "north_max": 35, "east_min": -5, "east_max": 25}, "altitude": 6, "look": "down", "pitch_deg": 35}` (`target` or `colour` needed; `altitude`, `look`, `pitch_deg` optional) |
| `GET /api/drone/search/candidates` | none |
| `GET /api/drone/search/candidates/:id/frame` | none (JPEG) |
| `POST /api/drone/search/confirm` | `{"id": 2, "altitude": 6}` |
| `POST /api/drone/gimbal` | `{"pitch": -30, "yaw": 0}` |
| `POST /api/drone/hover-over-car` | `{"altitude": 5, "followSeconds": 0}` (both optional) |
| `POST /api/drone/measure` | `{"target": "tree"}` (optional) |
| `POST /api/ai/dispatch` (alias `/api/drone/dispatch`) | `{"prompt": "Take off to 10 meters"}` |

AI tool calls: `{"actions":[{"tool":"takeoff","args":{"altitude":5}}]}`
Tools: `takeoff(altitude)`, `land()`, `flyTo(latitude, longitude, altitude)`, `measureTarget(target_object)`, `hoverOverCar(followSeconds)`, `searchArea(target, colour, area, altitude, look)`, `landOnPad()`, `returnToLaunch()`.

A measurement waits for any climb to finish, then returns `{"status":"TARGET_MEASURED","target":"tree","estimatedHeightMeters":6.0,"distanceMeters":15.0,"confidence":0.95}`. If there is no stable result in 15 s, the request fails with HTTP 500 and the reason. `COMPANION_URL` overrides the vision node's address.

A pad landing returns `{"status":"PAD_LANDING_INITIATED","padNorthMeters":2.0,"padEastMeters":1.5}`, or HTTP 500 with the reason.

A car hover returns `{"status":"HOVERING_OVER_CAR","offsetMeters":0.2,"altitude":5}` once within 0.4 m of the car, looking straight down, and after `followSeconds` of following. It fails with HTTP 500 and "No red car found" or "Lost the red car".

A search returns `{"status":"SEARCH_FINISHED","colour":"red","candidates":[...]}` (or `SEARCH_BLOCKED` with a `reason`) once the sweep ends; it fails with HTTP 500 if the sweep fails or does not end in 240 s; the second look comes after that and takes about a minute for each candidate. A confirm goes to the place that the second look gave and returns `{"status":"GOING_TO_CANDIDATE",...}` straight away.

## Agent layer (designed; section 5 of `docs/ARCHITECTURE_AND_SETUP.md`)
Status of this section: the limits file, the drone service and the supervisor (phase 12), its photos, the skills `look`, `find`, `judge` and `known`, and `see` of the model interface (phase 14), the sandbox with its limits, pausing and rehearsal, and `decide` (phase 15), and the gateway additions, the ask flow, `write`, `choose` and the mission folder (phase 16, against the fake drone) are **verified**; the other skills are **built** (phase 15, on the fake drone and in one try-out flight) but have no check of their own yet; everything else is **designed** and its ports are proposed. The types and a fake of each piece exist (`contracts.agent`, `contracts.fakes`). The endpoints above stay as they are until a phase replaces them.

**Contracts between components** (components are in section 5.2 of `docs/ARCHITECTURE_AND_SETUP.md`). Each is defined in the paragraphs below, in `contracts.agent` as pydantic models, and has a fake on the provider's side (`contracts.fakes`), except Sensing and Truth, whose fakes are saved frames and folders of later phases. A field the other side does not know is refused.
| Contract | Between | Defined in |
| :-- | :-- | :-- |
| Gateway API | Browser and gateway | "Commands" and "Dashboard, missions and live video" above, plus "Gateway additions" |
| Agent messages | Gateway and mission manager | "Gateway additions" (`AGENT_UPDATE`, `ASK`, reply) |
| Model interface | Mission manager and model client | "Model interface" |
| Skills and events | Program and skill runtime; skill runtime and mission manager | "Skills", "Events" |
| Drone service | Skill runtime and drone service | "Drone service" |
| Limits and supervisor state | Drone service and supervisor | "Limits file", "Drone service" |
| Sensing | Sensing and drone service or supervisor | The ROS 2 topics above: `/camera/image_raw` with `/camera/depth`, `/lidar/points`, `/lidar/scan` |
| Truth and mission folder | Scorer and worlds, scorer and mission manager | "Test truth file", "Mission folder" |

**Gateway additions.** Every endpoint and message above stays. Added (phase 16):
- `POST /api/agent/mission` `{"request":"Can you find an opening into this building."}` returns 202 `{"id":4}`. 409 while a mission of either kind runs. If the last mission left the drone in the air, the new one goes on from there.
- `POST /api/agent/reply` `{"id":4,"text":"2"}` answers the open question, or says something new while nothing is asked; the drone then changes its plan at the next skill call. 409 when that mission is over.
- `GET /api/agent/missions/<id>/report` returns `{"id":4,"request":"...","state":"done","answer":"found","text":"...","pictures":[{"label":"...","image":"..."}]}`, 404 without one. `GET /api/agent/photos/<id>-<name>.jpg` is a picture of a mission.
- WebSocket, same envelope as today (`type`, `data`, `timestamp`): `AGENT_UPDATE` `{"id":4,"request":"...","state":"asking","description":"...","doing":"...","programs":[{"n":1,"state":"done"}],"events":[{"at":0,"kind":"found","note":"..."}],"report":null,"pictures":[],"started_at":0,"ended_at":null}` on connecting and on every change. `state` is `planning`, `rehearsing`, `flying`, `asking`, `redeciding`, `reporting`, `done`, `failed` or `stopped`; `request` is the latest command. `ASK` `{"id":4,"question":"...","options":[{"n":1,"label":"...","image":"/api/agent/photos/<id>-<name>.jpg"}],"wait_s":120}`; a page that connects later gets the seconds that are left.
- Stop, Land and Return keep their endpoints and meanings, and end the mission first. Typing "stop" or "come home" does the same; neither goes through the model.

**Frame.** Metres north and east of the takeoff point, and height above it. Latitude and longitude never reach the model or the program.

**Skills** (Python signatures, as the sandbox type-checks them):
```python
take_off(height: float) -> None
land() -> None
go_to(point: Point, face: Point | None = None) -> None
move(forward: float, right: float, up: float) -> None
aim(target: Point | Sighting | Heading | Tilt | tuple[float, float]) -> None   # (heading, tilt); drone turns, gimbal tilts
view_from(target: Sighting, distance: float, bearing: float, height: float) -> None
look() -> Photo
find(what: str, photo: Photo | None = None) -> list[Sighting]
look_around(what: str, tilt: float = -15) -> list[Sighting]   # eight photos, one for each 45 degrees; everything found, each thing once, not yet checked: known(what) does that. The drone turns on and takes the next photo while the model judges the last one (at most `AHEAD` = 2 photos ahead, the model one question at a time); flying to what is too far to measure or cut off by the picture waits until the turn is over
search(what: str, until: Literal['all', 'first', 'mine'] = 'all', views: list[View] | None = None) -> Search   # looks through the views (the eight directions on the spot when None), judging each photo while the drone moves on; `until` is the finish line
judge(question: str, about: Photo | Sighting) -> Verdict
area(target: Sighting | Area) -> Area
rectangle(north_south: str, east_west: str) -> Area   # the user's words: rectangle("30 to 10 m south", "5 m west to 12 m east")
sweep(area: Area | Sighting, object_size: float, height: float | None = None) -> list[View]
ring(target: Sighting, distance: float, heights: list[float], count: int) -> list[View]
distance(a: Point | Sighting, b: Point | Sighting) -> float   # along the ground, heights ignored
known(what: str | None = None) -> list[Sighting]
state() -> State
tell_user(text: str) -> None
ask_user(question: str, options: list[Sighting | str] = [], wait_s: int = 120) -> Reply
checkpoint(why: str) -> NoReturn
done(answer: str, evidence: list[Sighting], not_checked: list[View | str]) -> NoReturn
```
Types: `Point(north, east, up)`, `Heading(degrees)` (0 to 360, clockwise from north), `Tilt(degrees)` (negative looks down), `View(point, aim)` (both points). `Photo(id, taken_at, position, heading, tilt, width, height)` with the JPEG and depth image kept by the runtime. `Sighting(id, label, confidence, north, east, up, size_m, top_m, photo, recess_m, cut_off, seen_from)`; `id` is a number; `seen_from` is a list of `{bearing, height}`. `Verdict(answer: "yes" | "no" | "unsure", reason: str)`. `Area(outline: list[Point])`. `State(battery_percent, minutes_left, flying, position, limits)`. `Reply(text, choice: Sighting | str | None)`, with both empty when there was no answer.
**What the skills that see return** (`agent.eyes`, `agent.sight`; phase 14). `find` gives one sighting for each thing of that description in the photo.
- Place: of something standing on flat ground or before a wall, the middle of the ground it covers in all the views it was seen whole; of an opening, the middle of the hole in the wall; of anything else, half its depth behind the front that was measured. One view of something long, such as a van, shows only its near sides and can be 0.7 m off; two views from different sides bring it within 0.5 m. A thing with no depth (farther than 30 m, or sky) is left out.
- `size_m` is its larger side as seen, `top_m` the level of its top above takeoff (to fly over it, go higher than that), `height_m` how tall it stands: its top above the ground at its foot, found from the flat ground round it and the lowest of its pixels. It is `top_m` when that ground was not seen (nothing flat round it, or its foot is out of the picture), so on level ground they agree and on a slope only `height_m` is the tree's height. `recess_m` is how much farther its middle is than the surface around it: over 0.3 is an opening one can see into, about 0 is flush (closed, painted or glass), negative stands out; null when nothing around it was measured, such as a crown before the sky. `cut_off` means it touches the edge of the photo.
- `confidence` is the probability the model gave to there being such a thing, against ending its list; it is not a measured accuracy.
- Sightings with the same words within 0.75 m, or half the thing's size if that is more, become one. Two things in one photo are never one. Other words make a new sighting, also for the same thing.
- `judge` about a sighting sends a close-up from the photo that shows it best, with its measured size and recess in words; about a photo it sends the photo. `find` raises `TooDark` when the photo's mean brightness is under 20 of 255.

**What the skills that plan and fly do** (`agent.runtime`, `agent.views`; phase 15).
- The program flies the whole flight: it takes off, chooses every height, and lands or stays in the air. Nothing takes off before it or lands after `done`; only the supervisor's limits act by themselves. `take_off` in the air and anything that flies on the ground raise `Lost`. `land` comes down where the drone is; coming home is `go_to` over the start, then `land`. After landing elsewhere, heights count from the ground there.
- Every flight of a skill goes round what is in the way (`agent.pilot`, `agent.space`; phase 17). The runtime keeps a map of half-metre cubes from the lidar (`GET /scan`) and from every photo's depth, and plans a way that keeps 3 m from things to the sides and 2.5 m above and below them. It flies it in straight legs, 5 m near things and 18 m in the open, looks round twice a second meanwhile and plans again when something comes into view. Space that nobody has looked into is looked at first: with the lidar, with the camera (the gimbal goes 45 degrees up), or from a few metres aside; a climb is therefore often a slope. These looks do not count as photos of the mission. A place with something closer than that is moved by up to 0.75 m, or is `Blocked`; so is a place no way leads to, or one whose way cannot be seen. A place outside the limits is `LimitReached`. When the supervisor stops a flight for a reason the map does not show, the skill raises its `Blocked`.
- With `face` it ends aimed at that place; straight down, the top of the picture is north. `up` is height above the takeoff point everywhere.
- `known(what)` with a description looks again at what `find` found of it and has not been checked: from up to three sides (4 m or more away, 3 m above its top, 120 degrees apart, as far as they can be reached), one photo each, on which `Eyes.check` (below) decides: `clear` votes yes, `no` votes no, `maybe` neither way. A side where it is not found again votes no, one that cuts it off votes neither way, and a thing with more noes than yeses is forgotten and the user told (`told` event). It flies, so call it after the search, not inside it; each thing is checked once, and only while flying; one call checks for at most 150 s and the next goes on with the rest, because a skill call may take 240 s. Sizes of the things left that differ by more than 3 times are said to the user, not judged: the model's idea of a toy car's size was no use (0.05 to 0.15 m for one of 0.4 m). What `find` returns is not checked.
- `find(what)` (no photo given) with something the model boxes but that has no depth (beyond the depth camera's 30 m): the ground under it gives a rough distance, the drone flies toward it until it is about 20 m away, looks again and measures it, up to 3 times for each of the 2 nearest, and comes back to where it was. If that fails the user is told what was seen and how far away it is, and `find` gives none of it. A thing that stands before a lawn or a wall is measured by the pixels that stand out from it even when they are only a few per cent of its box (a trunk, a mast, a sparse crown).
- `view_from` and `ring` keep at least half the thing's `size_m` plus 3.4 m from its middle, whatever distance is asked for, and first back away from a thing that was `cut_off` until it is seen whole, so its size is measured. On the way to a view the depth in the middle of the picture is compared with the expected distance every 5 m; on arrival the thing is looked for again. One that has moved by up to 4 m gets the view at its new place; one that is not found raises `Lost`, and `known()` no longer gives it.
- `find` without a photo backs away in the same way when something nearer than 4 m does not fit into the picture, and comes back to where it was.
- `judge` takes yes-or-no questions only; a question that starts with how, what, which, where, who, when or why is a `ValueError` (sizes and places are fields of a sighting). `land` raises `Blocked` when a known thing over 0.5 m high is below, and does nothing on the ground. `done`'s evidence may be one sighting or photo, a list, or nothing.
- `search` returns `Search(things, stopped, left)`: `stopped` is `finished` (every view visited), `early` (a clear match, or the user said "That's it"; `things[0]` is that one) or `home` (the user said "Come home"); `left` is the views not visited. `until='all'` never stops early and does not check finds in the turn (`known(what)` does); `'first'` and `'mine'` check each find with `Eyes.check` while the drone goes on: no drops it, maybe gets a closer look (up to three sides, the first side that is sure settles it), clear ends a `'first'` search. `'mine'` asks `ask_user("...", [find, "Keep looking", "Come home"])`: the find ends it, "Keep looking" goes on with the views left and leaves that find out of `things`, no answer keeps it and goes on. `known(what)` also stops at the first side that is sure. The drone is back on the spot before the next aimed view after a closer look.
- `Eyes.check(what, sighting) -> Check(verdict, name, colour, answer, reason)` (not a skill; `known` uses it) asks one question about a close-up of a find with a pink outline round it and its measured size in words: what is inside, its colour, and whether it is `what` (yes, no or unsure). The model's own words fit when every word of `what` (colours included) is in its name or colour, or when `compare` says they mean the same ("sphere" for a ball; asked only when the words do not settle it, each pair once). `verdict` is `clear` when it says yes and its words fit, `no` when it says no and they do not, `maybe` for the rest. Something asked for as a toy, miniature or mini is `clear` only when it measures 1 m or less across. The model's own certainty is not used: a plain tree was called a coconut tree at 99.9 %. Scored with `python -m checks.assess <folder>`; `test_photos/finds` holds labelled finds, all from the simulator.
- `rectangle` takes distances with directions and sets the signs itself; two directions that do not belong together, or a single distance, are a `ValueError`.
- `sweep` gives rows of views straight down with 20% overlap, at the height from which the object is 48 pixels wide, or at `height`. `LimitReached` when the object cannot be seen from there, or when it would take more than 60 photos.
- `ring` gives at most 60 views, the first one north of the target. `area` is the hull of the level ground measured inside the sighting's box, in the photo that shows it best.
- `ask_user` waits 120 s at most, whatever the program asks for. With no answer the reply is empty (no `choice`), so a program that asks "Shall I come back?" with the options `Come back` and `Stay here` and acts on `choice != "Stay here"` comes home and lands when nobody answers.
- Where one sighting belongs (`area`, `sweep`, `go_to` fields, `judge`), a list of sightings stands for its surest one; an empty list is a `ValueError`.

Errors: `Blocked`, `LimitReached`, `TooDark`, `Lost`, all of them a `SkillError`; `str(error)` is the reason. An argument that makes no sense is a `ValueError`. `find` returning `[]` is not an error. `checkpoint` and `done` never return; the mission manager receives them as events.

**Sandbox** (Mac, `agent.sandbox`; phase 15). `check(program) -> list[str]` gives what the type check finds, by line. `run(program, skills, pause) -> ProgramResult(event, findings, calls, saved)` runs it: `findings` are what `done` was given, `calls` every skill call with its arguments. `pause()` is asked before each skill call; when it gives an event, the program is saved and comes back with that event and `saved`, a text that `resume(saved, skills, pause)` goes on from, in any process, with the call that was due and with what it had used of its limits. Resume only what `run` itself saved.
- How a program can end: `done`; `checkpoint` (also when it runs out without either); `blocked` for a `Blocked` that it did not catch; `surprise` for `Lost` or `TooDark`; `error` for everything else, with the line and the reason.
- A program cannot catch the end of its limits (computing, memory, number of skill calls), and any use of a file, the network, a clock wait or a module outside the sandbox ends it. A skill that takes longer than its time raises `Lost`.
- Programs have no classes of errors of their own, because the sandbox has none; the four above borrow the names of file errors inside it, which shows only in raw tracebacks.

**Events** to the mission manager, each with the program's state: `found`, `not_found`, `blocked`, `battery_low`, `battery_return`, `surprise`, `user_message`, `limit_used`, `checkpoint`, `done`, `error`; and for the record and the dashboard `told`, `asked` and `answered`. `battery_return`, `limit_used` and `stop` bypass the model.

**Limits file** (VM, `simulation/worlds/<world>.limits.json`, read once by the supervisor when it starts; `LIMITS_FILE` names another): `height_min_m`, `height_max_m`, `home_radius_m`, `geofence` (corners as [north, east]), `speed_mps`, `speed_near_mps`, `near_m`, `obstacle_stop_m`, `battery_reserve_points`, `link_silence_s`, `mission_time_s`. All are needed; with one missing, unknown or senseless the supervisor does not start, and `phase1_up.sh` fails. Distances are from the start point, speeds over the ground. Program and mission budgets (computing 2 s, memory 32 MB, 150 skill calls, 240 s per call, 8 programs, 60 photos, 4 questions, 15 min) are set by the mission manager, not this file.

**Drone service** (VM, TCP 8100, HTTP and JSON): `POST /take_off` `{"up":6}`, `POST /land` `{}`, `POST /fly` `{"point":{"north":0,"east":0,"up":5},"face":null}`, `POST /move` `{"forward":0,"right":0,"up":0}`, `POST /aim` `{"heading":null,"tilt":-5}`, `GET /state` `{"battery_percent":80.1,"minutes_left":9.5,"flying":true,"position":{...},"limits":{...}}`. A movement is answered with `{}` when it has ended (at most 90 s). Height is trimmed into the limits. HTTP 409 `{"error":"Blocked"|"LimitReached"|"Lost","reason":"..."}` when the supervisor refuses or stops it; `Lost` also when another command takes over or the drone is not in the air (or, for `/take_off`, already is). A takeoff is refused with `LimitReached` when the battery is at its return level. The gateway's own takeoff, landing and return stay for the dashboard. HTTP 400 for a request that makes no sense. The nose turns towards the target on the way, because the lidar does not see behind. **Every request is a sign of life:** while a movement runs, ask for `/state` at least once a second; after 1.5 s of silence the drone hovers, after `link_silence_s` it goes home, also when it only waits. A mission therefore runs inside `DroneClient.in_touch()`, which asks for `/state` twice a second while the model thinks. 
`POST /look` takes a photo with its depth image and where the camera was, all from one moment: `{"photo_id":"3","taken_at":1798441161.8,"position":{...},"heading":269.5,"tilt":-8.0,"width":1280,"height":720,"focal_px":1108.5}`. `position` is the camera's, `up` above the takeoff point; looking straight down, `heading` is the way the top of the picture points. It waits until drone and camera have held still for 0.7 s (0.1 m, 0.3 degrees; the drone's own heading too, and only new readings count: a repeated reading is not standing still, and the camera's own reading, about 5 a second, must be from the still time, with no silence over 0.4 s) and answers 409 `Lost` ('... does not hold still') if that takes over 10 s; the agent's `look` then asks again, up to 3 times, before it raises. `GET /photos/<id>.jpg` is the picture and `GET /photos/<id>/depth.png` its depth, 16-bit grey in millimetres along the camera's axis, 0 where nothing was measured. The last 20 photos are kept, 404 after that.
`GET /scan` is what the lidar sees now, at most 0.5 s old: `{"position":{...},"attitude":[w,x,y,z],"turning":0.4,"rows":31,"columns":271,"lowest":-30,"row_step":2,"first":-135,"column_step":1,"ranges_cm":[...]}`. `position` is the lidar's, `attitude` turns the drone's forward-right-down into north-east-down, `turning` is in degrees a second (directions are off above about 12). The rows run from the lowest ring up, the columns from left to right in degrees right of the nose; 0 is nothing within 30 m. Behind the drone, 90 degrees wide, it sees nothing. 409 `Lost` without a lidar.

**Supervisor** (VM, TCP 8101): `GET /supervisor` `{"state":"clear|blocked|returning","nearest_m":null,"limits":{...},"age_ms":50}`. Only for the drone service, refused from other machines: `POST /fly` `{"point":{...},"face":<degrees or null>}` returns `{"id":1}`, `POST /take_off` `{"up":6}` and `POST /land` the same, `POST /tilt` `{"tilt":-40}`, `POST /contact`, and `GET /flight` with `flying`, the position, heading, tilt, battery, and the last target's `state` (`flying`, `arrived`, `failed`), `error` and `reason`.

**Model interface** (five calls, one file): `decide(summary, attempt=0) -> {"description": str, "program": str}` (`attempt` above 0 is a retry: it draws with temperature 0.7 and its own seed, or the same mistake comes back; plain text with the program in one ```` ```python ```` block, not JSON; `ValueError` when there is none); `see(image, question, schema) -> Seen(answer, likelihoods)`: JSON matching the schema (boxes for `find`, `{"reason","answer"}` for `judge`), and for each entry of a list in it the probability the model gave to writing it; `compare(wanted, seen) -> "same" | "could be" | "different"` tells without a picture whether a thing described as `seen` is what is looked for (the model that sees answers; `could be` when its answer cannot be read); `write(record) -> str` words the report; `choose(question, options, text) -> int | "new" | "unclear"` tells which option an answer in the user's words means (from 1), or that it is a new command.

Which model answers: `AGENT_MODEL` (default `qwen3.5:4b`) writes programs and reports, and `AGENT_VISION_MODEL` (default: the same) looks at photos; set them in the environment or in `backend/.env`. A plain name is a model of Ollama on the Mac. `gemini/<model>`, `groq/<model>`, `openrouter/<model>` and `mistral/<model>` are models in the cloud (`gateway/cloud.py`), with the key in `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` or `MISTRAL_API_KEY`. The request, the examples and the photos are then sent to that provider. Cloud models give no token probabilities, so every box gets the likelihood 0.9. Google's models (Gemini, Gemma) are asked for boxes as `box_2d` [ymin, xmin, ymax, xmax], the order they were trained on, and `see` still answers in ours. A call refused by a limit per minute waits up to 65 s and is sent again; one refused for the day is a `RuntimeError`.

**Ask flow.** The mission manager sends `ASK` (see "Gateway additions"); the user's answer arrives as `POST /api/agent/reply`. Unanswered after `wait_s`, the skill returns a `Reply` with both fields empty. A number or an option's own words are taken as they are; anything else goes to `choose`. A new command given instead of an answer ends the program, and a new one is written from where the drone is. `Stop` and `Return` are never queued behind the model.

**Mission folder** (Mac): `missions/<id>/request.txt`, `plan_<n>.py`, `events.jsonl`, `photos/`, `record.txt` (the facts of the latest command), `report.md`, `mission.json` (what the report endpoint returns); the report's first line is the answer (`yes`, `no`, `found`, `not found`, `partly`, `could not tell`, `done`, `not done`). Every number in the report is in `record.txt`; a text from the model with another number is replaced by the facts themselves. `MISSIONS_DIR` names another folder.

**Test truth file** (one per world variant, scorer only): `{"world":"grove","variant":"ripe_far_side","objects":[{"label":"coconut","ripe":true,"north":0,"east":0,"up":0}],"openings":[],"cars":[]}`.

## Limits and open items
Known limits of these interfaces, and everything else not yet done, are listed under Open items in `docs/progress.md`.
