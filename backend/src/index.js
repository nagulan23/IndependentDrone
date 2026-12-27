import express from 'express';
import http from 'http';
import { WebSocketServer } from 'ws';
import cors from 'cors';
import dotenv from 'dotenv';
import { DroneController } from './mavsdk.js';
import { hoverOverCar } from './chase.js';
import { confirmCandidate, searchArea } from './search.js';
import { CompanionClient } from './companion.js';
import { parseNaturalLanguageCommand } from './llm.js';
import { Busy, Interrupted, MissionControl } from './mission.js';
import { askVision, BadQuestion } from './vision.js';

dotenv.config();

const app = express();
const server = http.createServer(app);
const wss = new WebSocketServer({ server });

app.use(cors());
app.use('/api/vision', express.json({ limit: '15mb' })); // photos; before the small default limit
app.use(express.json());

const drone = new DroneController(process.env.MAVSDK_SYSTEM_ADDRESS || 'udp://:14550');
const companion = new CompanionClient(process.env.COMPANION_URL);

const missions = new MissionControl({ drone, companion });

/** Measure the target in view once any climb has finished. */
async function measureTarget({ drone, companion }, target = 'tree') {
  await drone.waitForClimb();
  const m = await companion.measure();
  return {
    status: 'TARGET_MEASURED',
    target,
    estimatedHeightMeters: m.estimated_height_meters,
    distanceMeters: m.distance_meters,
    confidence: m.confidence,
  };
}

/** Land on the marked pad, but only if the downward camera can see it. Otherwise keep hovering. */
async function landOnPad({ drone, companion }) {
  await drone.waitForClimb();
  const pad = await companion.findPad();
  const result = await drone.precisionLand();
  return { ...result, padNorthMeters: pad.north_meters, padEastMeters: pad.east_meters };
}

/** What each step of a mission does. The names up to landOnPad are the language model's tools. */
const STEPS = {
  takeoff: ({ drone }, { altitude }) => drone.takeoff(altitude || 5.0),
  land: ({ drone }) => drone.land(),
  flyTo: ({ drone }, { latitude, longitude, altitude, yaw }) => drone.flyToLocation(latitude, longitude, altitude ?? 5.0, yaw),
  returnToLaunch: ({ drone }) => drone.returnToLaunch(),
  searchArea: (tools, args) => searchArea({ ...args, ...tools, ask: askVision }),
  hoverOverCar: (tools, { altitude, followSeconds }) => hoverOverCar({ ...tools, altitude: altitude ?? 5, followSeconds: followSeconds || 0 }),
  landOnPad: (tools) => landOnPad(tools),
  measureTarget: (tools, args) => measureTarget(tools, args.target_object),
  goToCandidate: (tools, args) => confirmCandidate({ ...tools, ...args }),
};
const execute = ({ tool, args }, tools) => {
  console.log(`[Mission] ${tool}`, args || {});
  return STEPS[tool](tools, args || {});
};

/** Run one step as a mission of its own, for the endpoints that fly the drone directly. */
async function fly(res, prompt, tool, args = {}) {
  try {
    const { results } = await missions.run({ prompt, plan: async () => [{ tool, args }], execute });
    res.json(results[0]);
  } catch (error) {
    refuse(res, error);
  }
}

const refuse = (res, error) => res.status(error instanceof Busy || error instanceof Interrupted ? 409 : 500).json({ error: error.message });

/** The operator's own command: ends whatever is running and goes first. */
const takeOver = (reason, command) => async (req, res) => {
  try {
    res.json(await missions.takeOver(reason, command));
  } catch (error) {
    refuse(res, error);
  }
};

// Health check endpoint
app.get('/api/health', (req, res) => {
  res.json({
    status: 'ok',
    service: 'Drone Orchestration Backend',
    droneConnected: drone.isConnected,
  });
});

// Connect to MAVSDK endpoint
app.post('/api/drone/connect', async (req, res) => {
  try {
    await drone.connect();
    const success = await drone.waitForVehicle(Number(req.body?.timeoutMs) || 10000);
    res.json({ success, message: success ? 'Connected to PX4 SITL' : 'Listening, but no vehicle heartbeat yet' });
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// Takeoff endpoint
app.post('/api/drone/takeoff', (req, res) => {
  const { altitude = 5.0 } = req.body;
  return fly(res, `Take off to ${altitude} m`, 'takeoff', { altitude });
});

// These three interrupt any mission, a sweep included
app.post('/api/drone/land', takeOver('Landing: stopped by the operator', () => drone.land()));
app.post('/api/drone/rtl', takeOver('Returning to launch: stopped by the operator', () => drone.returnToLaunch()));
app.post('/api/drone/stop', takeOver('Stopped by the operator', () => drone.hold()));

// Fly to GPS location
app.post('/api/drone/fly-to', (req, res) => {
  const { latitude, longitude, altitude = 5.0, yaw = 0 } = req.body;
  if (latitude == null || longitude == null) {
    return res.status(400).json({ error: 'latitude and longitude are required' });
  }
  return fly(res, `Fly to ${latitude}, ${longitude}`, 'flyTo', { latitude, longitude, altitude, yaw });
});

// Measure the target in the companion camera's view
app.post('/api/drone/measure', (req, res) => fly(res, 'Measure the target in view', 'measureTarget', { target_object: req.body?.target }));

// Ask the vision model a yes/no question about a photo (base64 JPEG or PNG)
app.post('/api/vision/ask', async (req, res) => {
  try {
    const { image, question, box = true } = req.body || {};
    if (typeof image !== 'string' || typeof question !== 'string') {
      return res.status(400).json({ error: 'image (base64) and question are required' });
    }
    const bytes = Buffer.from(image.replace(/^data:image\/\w+;base64,/, ''), 'base64');
    res.json(await askVision({ image: bytes, question, wantBox: box }));
  } catch (error) {
    res.status(error instanceof BadQuestion ? 400 : 502).json({ error: error.message });
  }
});

// Sweep an area for a thing described in words (target), of one colour, or both. With a target
// the vision model looks at each candidate and the likeliest comes first.
app.post('/api/drone/search', (req, res) => {
  const { target, colour, area, altitude, look, pitch_deg: pitchDeg } = req.body || {};
  return fly(res, `Search for ${target || colour}`, 'searchArea', { target, colour, area, altitude, look, pitchDeg });
});

app.get('/api/drone/search/candidates', async (req, res) => {
  try {
    res.json({ candidates: await companion.searchCandidates() });
  } catch (error) {
    res.status(502).json({ error: error.message });
  }
});

app.get('/api/drone/search/candidates/:id/frame', async (req, res) => {
  try {
    res.type('image/jpeg').send(await companion.candidateFrame(req.params.id));
  } catch (error) {
    res.status(404).json({ error: error.message });
  }
});

// Hover over a candidate the operator has looked at and confirmed
app.post('/api/drone/search/confirm', (req, res) => {
  const { id, altitude = 6 } = req.body || {};
  return fly(res, `Hover above candidate ${id}`, 'goToCandidate', { id, altitude });
});

// The browser's WebRTC offer goes to the drone's video node; the video then flows straight
// from the drone's computer to the browser, not through this server.
app.post('/api/video/offer', async (req, res) => {
  try {
    const { sdp, type, camera } = req.body || {};
    if (typeof sdp !== 'string' || type !== 'offer') return res.status(400).json({ error: 'a WebRTC offer is required' });
    res.json(await companion.videoOffer({ sdp, type, camera }));
  } catch (error) {
    res.status(502).json({ error: error.message });
  }
});

// What the drone's own obstacle guard is doing (it holds the drone before it reaches a wall)
app.get('/api/drone/safety', async (req, res) => {
  try {
    res.json(await companion.guard());
  } catch (error) {
    res.status(502).json({ error: `Obstacle guard unreachable: ${error.message}` });
  }
});

// Point the camera gimbal; pitch is negative below the horizon, yaw is from the nose
app.post('/api/drone/gimbal', async (req, res) => {
  try {
    const { pitch, yaw = 0 } = req.body || {};
    if (typeof pitch !== 'number' || typeof yaw !== 'number') {
      return res.status(400).json({ error: 'pitch and yaw must be numbers (degrees)' });
    }
    res.json(await drone.pointGimbal(pitch, yaw));
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// Find the red car with the gimbal camera and hover over it
app.post('/api/drone/hover-over-car', (req, res) => {
  const { altitude = 5, followSeconds = 0 } = req.body || {};
  return fly(res, 'Hover over the red car', 'hoverOverCar', { altitude, followSeconds });
});

// Land on the marked pad, guided by the downward camera
app.post('/api/drone/land-on-pad', (req, res) => fly(res, 'Land on the pad', 'landOnPad'));

// AI Natural Language Dispatch endpoint (Ollama + Function Calling)
app.post(['/api/ai/dispatch', '/api/drone/dispatch'], async (req, res) => {
  const { prompt } = req.body;
  if (!prompt) return res.status(400).json({ error: 'prompt is required' });
  try {
    console.log(`[AI Dispatcher] User command: "${prompt}"`);
    const { steps: actions, results } = await missions.run({ prompt, plan: () => parseNaturalLanguageCommand(prompt), execute });
    res.json({
      success: true,
      message: actions.length ? `Executed: ${actions.map((a) => a.tool).join(', ')}` : 'No actions recognised',
      prompt,
      actions,
      results,
    });
  } catch (error) {
    console.error('[AI Dispatcher] Error:', error.message);
    refuse(res, error);
  }
});

// What the drone is doing, as the dashboard shows it
app.get('/api/drone/mission', (req, res) => res.json(missions.snapshot()));

// Telemetry snapshot endpoint
app.get('/api/drone/telemetry', (req, res) => {
  res.json(drone.getTelemetry());
});

const missionUpdate = () => JSON.stringify({ type: 'MISSION_UPDATE', data: missions.snapshot(), timestamp: Date.now() });
missions.on('change', () => {
  const update = missionUpdate();
  for (const ws of wss.clients) if (ws.readyState === ws.OPEN) ws.send(update);
});

// WebSocket Telemetry Broadcaster (Sends telemetry to UI clients every 500ms)
wss.on('connection', (ws) => {
  console.log('[WebSocket] Client connected to telemetry stream');
  ws.send(JSON.stringify({ type: 'CONNECTED', message: 'Telemetry stream initialized' }));
  ws.send(missionUpdate());

  const telemetryInterval = setInterval(() => {
    if (ws.readyState === ws.OPEN) {
      ws.send(
        JSON.stringify({
          type: 'TELEMETRY_UPDATE',
          data: drone.getTelemetry(),
          timestamp: Date.now(),
        })
      );
    }
  }, 500);

  ws.on('close', () => {
    console.log('[WebSocket] Client disconnected');
    clearInterval(telemetryInterval);
  });
});

const PORT = process.env.PORT || 4000;
server.listen(PORT, () => {
  console.log(`[Backend] Cloud Orchestration Server listening on port ${PORT}`);
  drone.connect().catch((err) => console.error('[MAVLink] Could not open the PX4 link:', err.message));
});

