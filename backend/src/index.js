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

/** Measure the target in view once any climb has finished. */
async function measureTarget(target = 'tree') {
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
async function landOnPad() {
  await drone.waitForClimb();
  const pad = await companion.findPad();
  const result = await drone.precisionLand();
  return { ...result, padNorthMeters: pad.north_meters, padEastMeters: pad.east_meters };
}

const chase = (opts = {}) => hoverOverCar({ drone, companion, ...opts });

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
app.post('/api/drone/takeoff', async (req, res) => {
  try {
    const { altitude = 5.0 } = req.body;
    const result = await drone.takeoff(altitude);
    res.json(result);
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// Land endpoint
app.post('/api/drone/land', async (req, res) => {
  try {
    const result = await drone.land();
    res.json(result);
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// Return to launch
app.post('/api/drone/rtl', async (req, res) => {
  try {
    res.json(await drone.returnToLaunch());
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// Fly to GPS location
app.post('/api/drone/fly-to', async (req, res) => {
  try {
    const { latitude, longitude, altitude = 5.0, yaw = 0 } = req.body;
    if (latitude == null || longitude == null) {
      return res.status(400).json({ error: 'latitude and longitude are required' });
    }
    const result = await drone.flyToLocation(latitude, longitude, altitude, yaw);
    res.json(result);
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// Measure the target in the companion camera's view
app.post('/api/drone/measure', async (req, res) => {
  try {
    res.json(await measureTarget(req.body?.target));
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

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
app.post('/api/drone/search', async (req, res) => {
  try {
    const { target, colour, area, altitude, look, pitch_deg: pitchDeg } = req.body || {};
    res.json(await searchArea({ drone, companion, ask: askVision, target, colour, area, altitude, look, pitchDeg }));
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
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
app.post('/api/drone/search/confirm', async (req, res) => {
  try {
    const { id, altitude = 6 } = req.body || {};
    res.json(await confirmCandidate({ drone, companion, id, altitude }));
  } catch (error) {
    res.status(500).json({ error: error.message });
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
app.post('/api/drone/hover-over-car', async (req, res) => {
  try {
    const { altitude = 5, followSeconds = 0 } = req.body || {};
    res.json(await chase({ altitude, followSeconds }));
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// Land on the marked pad, guided by the downward camera
app.post('/api/drone/land-on-pad', async (req, res) => {
  try {
    res.json(await landOnPad());
  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});

// AI Natural Language Dispatch endpoint (Ollama + Function Calling)
app.post(['/api/ai/dispatch', '/api/drone/dispatch'], async (req, res) => {
  try {
    const { prompt } = req.body;
    if (!prompt) {
      return res.status(400).json({ error: 'prompt is required' });
    }

    console.log(`[AI Dispatcher] User command: "${prompt}"`);
    const actions = await parseNaturalLanguageCommand(prompt);
    
    const executionResults = [];
    for (const action of actions) {
      console.log(`[AI Dispatcher] Executing tool: ${action.tool} with args:`, action.args);
      if (action.tool === 'takeoff') {
        const res = await drone.takeoff(action.args?.altitude || 5.0);
        executionResults.push(res);
      } else if (action.tool === 'land') {
        const res = await drone.land();
        executionResults.push(res);
      } else if (action.tool === 'flyTo') {
        const { latitude, longitude, altitude } = action.args || {};
        executionResults.push(await drone.flyToLocation(latitude, longitude, altitude ?? 5.0));
      } else if (action.tool === 'returnToLaunch') {
        executionResults.push(await drone.returnToLaunch());
      } else if (action.tool === 'searchArea') {
        executionResults.push(await searchArea({ ...action.args, drone, companion, ask: askVision }));
      } else if (action.tool === 'hoverOverCar') {
        executionResults.push(await chase({ followSeconds: action.args?.followSeconds || 0 }));
      } else if (action.tool === 'landOnPad') {
        executionResults.push(await landOnPad());
      } else if (action.tool === 'measureTarget') {
        executionResults.push(await measureTarget(action.args?.target_object));
      }
    }

    res.json({
      success: true,
      message: actions.length ? `Executed: ${actions.map((a) => a.tool).join(', ')}` : 'No actions recognised',
      prompt,
      actions,
      results: executionResults,
    });
  } catch (error) {
    console.error('[AI Dispatcher] Error:', error.message);
    res.status(500).json({ error: error.message });
  }
});

// Telemetry snapshot endpoint
app.get('/api/drone/telemetry', (req, res) => {
  res.json(drone.getTelemetry());
});

// WebSocket Telemetry Broadcaster (Sends telemetry to UI clients every 500ms)
wss.on('connection', (ws) => {
  console.log('[WebSocket] Client connected to telemetry stream');
  ws.send(JSON.stringify({ type: 'CONNECTED', message: 'Telemetry stream initialized' }));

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

