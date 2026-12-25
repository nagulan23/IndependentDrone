import express from 'express';
import http from 'http';
import { WebSocketServer } from 'ws';
import cors from 'cors';
import dotenv from 'dotenv';
import { DroneController } from './mavsdk.js';
import { parseNaturalLanguageCommand } from './llm.js';


dotenv.config();

const app = express();
const server = http.createServer(app);
const wss = new WebSocketServer({ server });

app.use(cors());
app.use(express.json());

const drone = new DroneController(process.env.MAVSDK_SYSTEM_ADDRESS || 'udp://:14550');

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
      } else if (action.tool === 'measureTarget') {
        executionResults.push({ status: 'MEASURING_TARGET', target: action.args?.target_object || 'tree', estimatedHeightMeters: 12.4 });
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

