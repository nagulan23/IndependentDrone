import React, { useState, useEffect, useRef } from 'react';
import { 
  Play, 
  Square, 
  Navigation, 
  Compass, 
  Battery, 
  Activity, 
  Send, 
  Terminal, 
  Video, 
  CheckCircle2, 
  Wifi,
  WifiOff
} from 'lucide-react';

export default function App() {
  const [prompt, setPrompt] = useState('');
  const [loading, setLoading] = useState(false);
  const [logs, setLogs] = useState([
    { timestamp: new Date().toLocaleTimeString(), type: 'info', text: 'Dashboard initialized. Ready for drone orchestration.' }
  ]);
  
  const [telemetry, setTelemetry] = useState({
    latitude: 47.397742,
    longitude: 8.545594,
    relativeAltitudeMeters: 0.0,
    batteryRemainingPercent: 100,
    flightMode: 'HOLD',
    isArmed: false,
  });

  const [connected, setConnected] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const logsEndRef = useRef(null);

  useEffect(() => {
    const ws = new WebSocket('ws://localhost:4000');

    ws.onopen = () => {
      setWsConnected(true);
      addLog('Connected to Cloud Telemetry WebSocket stream.', 'success');
    };

    ws.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);
        if (message.type === 'TELEMETRY_UPDATE' && message.data) {
          setTelemetry(message.data);
          setConnected(true);
        }
      } catch (err) {
        console.error('Failed to parse WS message:', err);
      }
    };

    ws.onclose = () => {
      setWsConnected(false);
      addLog('WebSocket telemetry stream disconnected.', 'error');
    };

    return () => {
      ws.close();
    };
  }, []);

  useEffect(() => {
    logsEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  const addLog = (text, type = 'info') => {
    setLogs(prev => [...prev, { timestamp: new Date().toLocaleTimeString(), text, type }]);
  };
  const handleConnectDrone = async () => {
    try {
      addLog('Connecting to MAVSDK PX4 SITL endpoint...', 'info');
      const res = await fetch('/api/drone/connect', { method: 'POST' });
      const data = await res.json();
      if (data.success) {
        setConnected(true);
        addLog(data.message, 'success');
      } else {
        addLog('Connection attempt failed: ' + (data.message || 'Unknown error'), 'error');
      }
    } catch (err) {
      addLog('Error connecting to drone: ' + err.message, 'error');
    }
  };

  const handleTakeoff = async () => {
    try {
      addLog('Initiating drone takeoff to 5m...', 'info');
      const res = await fetch('/api/drone/takeoff', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ altitude: 5.0 })
      });
      const data = await res.json();
      addLog(`Takeoff response: ${JSON.stringify(data)}`, 'success');
    } catch (err) {
      addLog('Takeoff error: ' + err.message, 'error');
    }
  };

  const handleLand = async () => {
    try {
      addLog('Initiating landing sequence...', 'info');
      const res = await fetch('/api/drone/land', { method: 'POST' });
      const data = await res.json();
      addLog(`Landing response: ${JSON.stringify(data)}`, 'success');
    } catch (err) {
      addLog('Landing error: ' + err.message, 'error');
    }
  };

  const handleRTL = async () => {
    try {
      addLog('Executing Return to Launch (RTL)...', 'info');
      const res = await fetch('/api/drone/rtl', { method: 'POST' });
      const data = await res.json();
      addLog(`RTL response: ${JSON.stringify(data)}`, 'success');
    } catch (err) {
      addLog('RTL error: ' + err.message, 'error');
    }
  };

  const handleDispatch = async (e) => {
    e.preventDefault();
    if (!prompt.trim()) return;

    const userPrompt = prompt;
    setPrompt('');
    addLog(`[AI Dispatcher] User command: "${userPrompt}"`, 'info');
    setLoading(true);

    try {
      const res = await fetch('/api/drone/dispatch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: userPrompt })
      });
      const data = await res.json();
      addLog(`[AI Dispatcher] Result: ${data.message || JSON.stringify(data)}`, 'success');
      if (data.actionsExecuted) {
        data.actionsExecuted.forEach(act => {
          addLog(`Executed Action -> ${act.action}: ${JSON.stringify(act.result || act)}`, 'success');
        });
      }
    } catch (err) {
      addLog('Dispatch error: ' + err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans">
      <header className="bg-slate-900 border-b border-slate-800 px-6 py-4 flex items-center justify-between shadow-md">
        <div className="flex items-center space-x-3">
          <div className="bg-indigo-600 p-2 rounded-xl text-white">
            <Navigation className="w-6 h-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold bg-gradient-to-r from-indigo-400 to-cyan-400 bg-clip-text text-transparent">
              AI-Driven Cloud-to-Edge Drone Orchestration
            </h1>
            <p className="text-xs text-slate-400">PX4 SITL Simulator • ROS 2 Companion Computer • MAVSDK</p>
          </div>
        </div>
        <div className="flex items-center space-x-4">
          <div className="flex items-center space-x-2 bg-slate-800 px-3 py-1.5 rounded-full text-xs">
            {wsConnected ? <span className="text-emerald-400">WS Live</span> : <span className="text-rose-400">WS Disconnected</span>}
          </div>
          <button
            onClick={handleConnectDrone}
            className={`px-4 py-2 rounded-lg text-xs font-semibold ${connected ? 'bg-emerald-600 text-white' : 'bg-indigo-600 text-white'}`}
          >
            {connected ? 'Drone Connected' : 'Connect Drone'}
          </button>
        </div>
      </header>

      <main className="flex-1 p-6 grid grid-cols-1 lg:grid-cols-3 gap-6 max-w-[1600px] w-full mx-auto">
        <div className="flex flex-col space-y-6">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-xl flex flex-col space-y-4">
            <h2 className="text-sm font-semibold text-indigo-400 flex items-center space-x-2">
              <Terminal className="w-4 h-4" />
              <span>AI Mission Dispatcher</span>
            </h2>
            <p className="text-xs text-slate-400">
              Type free-flowing natural language instructions to control the drone.
            </p>
            <form onSubmit={handleDispatch} className="space-y-3">
              <textarea
                rows="3"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="e.g., Take off, fly to latitude 47.397, longitude 8.545, and measure tree height."
                className="w-full bg-slate-950 border border-slate-800 rounded-xl p-3 text-sm text-slate-200 resize-none focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <button
                type="submit"
                disabled={loading}
                className="w-full bg-indigo-600 hover:bg-indigo-500 text-white py-2.5 rounded-xl text-sm font-medium flex items-center justify-center space-x-2"
              >
                <Send className="w-4 h-4" />
                <span>{loading ? 'Processing...' : 'Dispatch Mission'}</span>
              </button>
            </form>
          </div>

          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-xl flex flex-col space-y-4">
            <h2 className="text-sm font-semibold text-slate-300 flex items-center space-x-2">
              <Compass className="w-4 h-4 text-cyan-400" />
              <span>Manual Flight Controls</span>
            </h2>
            <div className="grid grid-cols-2 gap-3">
              <button onClick={handleTakeoff} className="bg-emerald-600/20 text-emerald-300 py-2.5 rounded-xl text-xs flex items-center justify-center space-x-2">
                <Play className="w-4 h-4" /><span>Takeoff (5m)</span>
              </button>
              <button onClick={handleLand} className="bg-amber-600/20 text-amber-300 py-2.5 rounded-xl text-xs flex items-center justify-center space-x-2">
                <Square className="w-4 h-4" /><span>Land</span>
              </button>
              <button onClick={handleRTL} className="col-span-2 bg-cyan-600/20 text-cyan-300 py-2.5 rounded-xl text-xs flex items-center justify-center space-x-2">
                <Navigation className="w-4 h-4" /><span>Return to Launch (RTL)</span>
              </button>
            </div>
          </div>
        </div>

        <div className="flex flex-col space-y-6">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-xl flex flex-col space-y-4">
            <h2 className="text-sm font-semibold text-cyan-400 flex items-center space-x-2">
              <Activity className="w-4 h-4" /><span>Live Telemetry Stream</span>
            </h2>
            <div className="grid grid-cols-2 gap-3">
              <div className="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <span className="text-xs text-slate-500 block">Latitude</span>
                <span className="text-sm font-mono font-bold text-slate-200">{telemetry.latitude.toFixed(6)}</span>
              </div>
              <div className="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <span className="text-xs text-slate-500 block">Longitude</span>
                <span className="text-sm font-mono font-bold text-slate-200">{telemetry.longitude.toFixed(6)}</span>
              </div>
              <div className="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <span className="text-xs text-slate-500 block">Relative Altitude</span>
                <span className="text-sm font-mono font-bold text-emerald-400">{telemetry.relativeAltitudeMeters.toFixed(2)} m</span>
              </div>
              <div className="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <span className="text-xs text-slate-500 block">Battery Level</span>
                <span className="text-sm font-mono font-bold text-cyan-400 flex items-center space-x-1">
                  <Battery className="w-4 h-4" /><span>{telemetry.batteryRemainingPercent}%</span>
                </span>
              </div>
              <div className="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <span className="text-xs text-slate-500 block">Flight Mode</span>
                <span className="text-xs font-mono font-bold text-indigo-300">{telemetry.flightMode}</span>
              </div>
              <div className="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <span className="text-xs text-slate-500 block">Armed</span>
                <span className={`text-xs font-mono font-bold ${telemetry.isArmed ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {telemetry.isArmed ? 'ARMED' : 'DISARMED'}
                </span>
              </div>
            </div>
          </div>

          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-xl flex flex-col space-y-3">
            <h2 className="text-sm font-semibold text-purple-400 flex items-center space-x-2">
              <Video className="w-4 h-4" /><span>Companion Edge Vision (ROS 2)</span>
            </h2>
            <div className="bg-slate-950 p-4 rounded-xl border border-slate-800 text-xs space-y-1">
              <div>Subscribed: <span className="font-mono text-slate-200">/camera/image_raw</span></div>
              <div>Published: <span className="font-mono text-slate-200">/companion/tree_measurement</span></div>
              <div>Estimated Height: <span className="font-mono font-bold text-emerald-400">12.4 meters</span></div>
            </div>
          </div>
        </div>

        <div className="flex flex-col space-y-6">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-xl flex flex-col h-[520px]">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-semibold text-slate-300 flex items-center space-x-2">
                <Terminal className="w-4 h-4 text-indigo-400" /><span>Execution Log</span>
              </h2>
              <button onClick={() => setLogs([])} className="text-xs text-slate-500 hover:text-slate-300">Clear</button>
            </div>
            <div className="flex-1 bg-slate-950 border border-slate-800 rounded-xl p-4 overflow-y-auto font-mono text-xs space-y-2">
              {logs.map((log, idx) => (
                <div key={idx} className="flex items-start space-x-2">
                  <span className="text-slate-600">[{log.timestamp}]</span>
                  <span className={log.type === 'error' ? 'text-rose-400' : log.type === 'success' ? 'text-emerald-400' : 'text-slate-300'}>
                    {log.text}
                  </span>
                </div>
              ))}
              <div ref={logsEndRef} />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}

