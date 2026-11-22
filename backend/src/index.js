import express from 'express';
import http from 'http';
import { WebSocketServer } from 'ws';
import cors from 'cors';
import dotenv from 'dotenv';
import { DroneController } from './mavsdk.js';

dotenv.config();

const app = express();
const server = http.createServer(app);
const wss = new WebSocketServer({ server });

app.use(cors());
app.use(express.json());

const drone = new DroneController(process.env.MAVSDK_SYSTEM_ADDRESS || 'udp://:14540');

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
    const success = await drone.connect();
    res.json({ success, message: success ? 'Connected to PX4 SITL' : 'Connection failed' });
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

// Fly to GPS location
app.post('/api/drone/fly-to', async (req, res) => {
  try {
    const { latitude, longitude, altitude = 5.0, yaw = 0 } = req.body;
    if (!latitude || !longitude) {
      return res.status(400).json({ error: 'latitude and longitude are required' });
    }
    const result = await drone.flyToLocation(latitude, longitude, altitude, yaw);
    res.json(result);
  } catch (error) {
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
});

