// Search an area for things of a colour, and hover over one the operator confirms.
//
// The drone flies the sweep and finds the candidates by itself; this module starts it,
// waits, and hands the candidates (with their best frames) to whoever decides.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function searchArea({
  drone, companion, colour, area, altitude = 6, look = 'down', pitchDeg = 35, timeoutMs = 240000,
  pollMs = 1000, log = console.log,
}) {
  if (!['down', 'forward', 'wiper'].includes(look)) throw new Error('look must be down, forward or wiper');
  if (!colour) throw new Error('Say what colour to look for');
  await drone.waitForClimb();
  // Looking down finds small things on open ground and gives exact positions. A forward tilt
  // sees the sides of upright things far away; the wiper swings it left and right as well.
  await drone.pointGimbal(look === 'down' ? -90 : -pitchDeg, 0);
  await sleep(2500);
  await companion.startSearch({ colour, area, altitude, look, pitch_deg: pitchDeg });
  const end = Date.now() + timeoutMs;
  let status;
  let swing = 0;
  let nextSwing = 0;
  while (Date.now() < end) {
    await sleep(pollMs);
    status = await companion.searchStatus();
    if (status.state !== 'searching') break;
    if (look === 'wiper' && Date.now() >= nextSwing) {
      swing += 1;
      nextSwing = Date.now() + 4000;
      await drone.pointGimbal(-pitchDeg, swing % 2 ? 35 : -35, { yawRate: 25 }).catch(() => {});
    }
  }
  if (!status || status.state === 'searching') {
    await companion.stopSearch().catch(() => {});
    throw new Error(`Search not finished in ${timeoutMs / 1000} s`);
  }
  const candidates = await companion.searchCandidates();
  log(`[search] ${status.state}: ${candidates.length} candidate(s) for ${colour}`);
  const blocked = status.state === 'blocked';
  if (status.state === 'failed') throw new Error(`Search failed: ${status.reason}`);
  return { status: blocked ? 'SEARCH_BLOCKED' : status.state === 'stopped' ? 'SEARCH_STOPPED' : 'SEARCH_FINISHED',
    reason: status.reason, colour, look, candidates };
}

/** Fly to a candidate and hover above it. */
export async function confirmCandidate({ drone, companion, id, altitude = 6 }) {
  const candidates = await companion.searchCandidates();
  const found = candidates.find((c) => c.id === Number(id));
  if (!found) throw new Error(`No candidate ${id}; there are ${candidates.map((c) => c.id).join(', ') || 'none'}`);
  await drone.flyToLocation(found.latitude, found.longitude, altitude);
  return { status: 'GOING_TO_CANDIDATE', id: found.id, northMeters: found.north_meters, eastMeters: found.east_meters };
}
