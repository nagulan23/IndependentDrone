import { useCallback, useEffect, useRef, useState } from 'react';

const RECONNECT_MS = 2000;
const GUARD_POLL_MS = 2000;

/** Call the backend. Throws an Error with its reason, and the HTTP status in `status`. */
export async function call(method, path, body) {
  let res;
  try {
    res = await fetch(path, {
      method, headers: body && { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error('The backend cannot be reached');
  }
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) throw Object.assign(new Error(data?.error || 'The backend did not answer'), { status: res.status });
  return data;
}

/** Everything the backend pushes: telemetry twice a second, and the mission whenever it changes. */
export function useBackend() {
  const [online, setOnline] = useState(false);
  const [telemetry, setTelemetry] = useState(null);
  const [{ mission, search }, setState] = useState({ mission: null, search: null });
  const [agent, setAgent] = useState({ mission: null, question: null });
  const [guard, setGuard] = useState(null);

  useEffect(() => {
    let ws;
    let timer;
    let closed = false;
    const connect = () => {
      ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
      ws.onmessage = ({ data }) => {
        const message = JSON.parse(data);
        if (message.type === 'CONNECTED') {
          setOnline(true);
          setAgent({ mission: null, question: null }); // what is still going on follows at once
        } else if (message.type === 'AGENT_UPDATE') {
          setAgent((a) => ({ mission: message.data, question: message.data.state === 'asking' ? a.question : null }));
        } else if (message.type === 'ASK') setAgent((a) => ({ ...a, question: message.data }));
        else if (message.type === 'TELEMETRY_UPDATE') setTelemetry(message.data);
        else if (message.type === 'MISSION_UPDATE') setState(message.data);
      };
      ws.onclose = () => {
        if (closed) return;
        setOnline(false);
        setTelemetry(null); // old numbers would look live
        timer = setTimeout(connect, RECONNECT_MS);
      };
    };
    connect();
    return () => { closed = true; clearTimeout(timer); ws.close(); };
  }, []);

  useEffect(() => {
    let timer;
    let stopped = false;
    const poll = async () => {
      const state = await call('GET', '/api/drone/safety').catch(() => null);
      if (stopped) return;
      setGuard(state);
      timer = setTimeout(poll, GUARD_POLL_MS);
    };
    poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, []);

  const drone = online && telemetry?.connected ? telemetry : null;
  return { online, drone, guard, mission, search, agent };
}

/** Finished tasks seen by this page, newest first; `mission` is the present one, with at least `startedAt`. */
export function useHistory(mission) {
  const [history, setHistory] = useState([]);
  const last = useRef(null);
  useEffect(() => {
    if (last.current && last.current.startedAt !== mission?.startedAt) {
      const ended = last.current;
      setHistory((h) => [ended, ...h].slice(0, 6));
    }
    last.current = mission;
  }, [mission]);
  return history;
}

/** Runs a command and keeps the reason when it is refused. */
export function useCommand() {
  const [problem, setProblem] = useState(null);
  const send = useCallback(async (path, body) => {
    setProblem(null);
    try {
      await call('POST', path, body);
      return true;
    } catch (error) {
      setProblem(error.message);
      return false;
    }
  }, []);
  return { problem, send, dismiss: () => setProblem(null) };
}
