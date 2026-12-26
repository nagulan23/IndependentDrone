import { useEffect, useRef, useState } from 'react';
import { call } from './useBackend.js';

const RETRY_MS = 5000;
const CAMERAS = [['gimbal', 'Gimbal camera'], ['down', 'Downward camera']];

/** Live camera over WebRTC. The backend only passes the offer on; the video comes from the drone. */
export default function LiveVideo() {
  const [camera, setCamera] = useState('gimbal');
  const [problem, setProblem] = useState(null);
  const [live, setLive] = useState(false);
  const video = useRef(null);

  useEffect(() => {
    let pc;
    let timer;
    let ended = false;
    const retry = (reason) => {
      pc?.close();
      if (ended) return;
      setLive(false);
      setProblem(reason);
      clearTimeout(timer);
      timer = setTimeout(connect, RETRY_MS);
    };
    async function connect() {
      const mine = new RTCPeerConnection();
      pc = mine;
      mine.addTransceiver('video', { direction: 'recvonly' });
      mine.ontrack = ({ track }) => { video.current.srcObject = new MediaStream([track]); };
      mine.onconnectionstatechange = () => {
        if (mine === pc && ['failed', 'disconnected'].includes(mine.connectionState)) retry('The video connection was lost');
      };
      try {
        await mine.setLocalDescription(await mine.createOffer());
        if (ended) return;
        // No need to wait for our own addresses: the drone waits for us to call it.
        const { type, sdp } = mine.localDescription;
        const answer = await call('POST', '/api/video/offer', { type, sdp, camera });
        if (!ended) await mine.setRemoteDescription(answer);
      } catch (error) {
        if (mine === pc) retry(error.message);
      }
    }
    setLive(false);
    setProblem(null);
    connect();
    const leave = () => pc?.close(); // tells the drone to stop sending at once
    window.addEventListener('pagehide', leave);
    return () => { ended = true; clearTimeout(timer); leave(); window.removeEventListener('pagehide', leave); };
  }, [camera]);

  return (
    <section aria-label="Live video">
      <div className="relative aspect-[4/3] overflow-hidden rounded-md bg-black">
        <video
          ref={video} autoPlay muted playsInline data-testid="video" onPlaying={() => { setLive(true); setProblem(null); }}
          className={`h-full w-full object-contain ${live ? '' : 'invisible'}`}
        />
        {!live && (
          <p className="absolute inset-0 grid place-items-center px-8 text-center text-sm text-zinc-400">
            {problem ? `No video. ${problem}. Trying again.` : 'Connecting to the camera'}
          </p>
        )}
      </div>
      <div className="mt-2 flex gap-1" role="group" aria-label="Camera">
        {CAMERAS.map(([id, name]) => (
          <button
            key={id} type="button" aria-pressed={camera === id} onClick={() => setCamera(id)}
            className={`rounded px-3 py-1.5 text-sm ${camera === id ? 'bg-zinc-800 text-zinc-100' : 'text-zinc-400 hover:text-zinc-100'}`}
          >
            {name}
          </button>
        ))}
      </div>
    </section>
  );
}
