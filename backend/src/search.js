// Search an area for a thing described in words or by colour, and hover over one the operator confirms.
//
// The drone flies the sweep and finds the candidates by itself; this module starts it,
// waits, has the vision model rank the candidates when there is a description, and hands them
// (with their best frames) to whoever decides.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const DRONE_COLOURS = ['red', 'orange', 'yellow', 'green', 'blue'];

export async function searchArea({
  drone, companion, ask, target, colour, area, altitude = 6, look = 'down', pitchDeg = 35, timeoutMs = 240000,
  pollMs = 1000, settleMs = 2500, log = console.log, onProgress = () => {},
}) {
  if (!['down', 'forward', 'wiper'].includes(look)) throw new Error('look must be down, forward or wiper');
  if (!colour && !target) throw new Error('Say what to look for: a target in words, a colour, or both');
  // With a description the drone reports everything that stands out and the vision model
  // decides. A colour narrows that down only when the drone's detector knows it.
  if (target && !DRONE_COLOURS.includes(colour)) colour = 'any';
  onProgress({ phase: 'preparing' });
  await drone.waitForClimb();
  // Looking down finds small things on open ground and gives exact positions. A forward tilt
  // sees the sides of upright things far away; the wiper swings it left and right as well.
  await drone.pointGimbal(look === 'down' ? -90 : -pitchDeg, 0);
  await sleep(settleMs);
  await companion.startSearch({ colour, area, altitude, look, pitch_deg: pitchDeg });
  const end = Date.now() + timeoutMs;
  let status;
  let swing = 0;
  let nextSwing = 0;
  while (Date.now() < end) {
    await sleep(pollMs);
    status = await companion.searchStatus();
    if (status.state !== 'searching') break;
    onProgress({ phase: 'sweeping', waypoint: status.waypoint, waypoints: status.waypoints, seen: status.candidates });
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
  let candidates = await companion.searchCandidates();
  log(`[search] ${status.state}: ${candidates.length} candidate(s) for ${target || colour}`);
  const blocked = status.state === 'blocked';
  if (status.state === 'failed') throw new Error(`Search failed: ${status.reason}`);
  if (target) candidates = await rankCandidates({ companion, ask, target, candidates, log, onProgress });
  return { status: blocked ? 'SEARCH_BLOCKED' : status.state === 'stopped' ? 'SEARCH_STOPPED' : 'SEARCH_FINISHED',
    reason: status.reason, ...(target && { target }), colour, look, candidates };
}

// The model is cautious about odd-looking things: on the simulator's pictures right descriptions
// got a likelihood of 0.16 to 0.83 and wrong ones at most 0.005, so its plain "no" is not enough
// to write a candidate off. Set the limits again when real photos are available.
const LIKELY = 0.5;
const POSSIBLE = 0.05;

/** Ask the vision model about each candidate's picture and put the likeliest first. */
export async function rankCandidates({ companion, ask, target, candidates, log = console.log, onProgress = () => {} }) {
  const judged = [];
  const report = () => onProgress({
    phase: 'judging', judged: judged.length, total: candidates.length, candidates: [...judged, ...candidates.slice(judged.length)],
  });
  report();
  for (const candidate of candidates) { // one at a time: the Mac holds one model
    let vision;
    try {
      const image = await companion.candidateCrop(candidate.id);
      const { answer, confidence, likelihood } = await ask({
        image, wantBox: false, question: `Seen from a drone: is the main object in this picture a ${target}?`,
      });
      const verdict = answer === 'unsure' || (likelihood >= POSSIBLE && likelihood < LIKELY) ? 'possible'
        : likelihood >= LIKELY ? 'likely' : 'unlikely';
      vision = { verdict, answer, confidence, likelihood };
    } catch (error) {
      vision = { verdict: 'possible', answer: 'unsure', confidence: 0, likelihood: 0, error: error.message };
    }
    log(`[search] candidate ${candidate.id}: ${target}? ${vision.verdict} (${vision.likelihood})${vision.error ? ` ${vision.error}` : ''}`);
    judged.push({ ...candidate, vision });
    report();
  }
  // One that could not be judged goes before the clear noes, so nobody overlooks it.
  const order = ({ vision }) => (vision.answer === 'unsure' ? POSSIBLE : vision.likelihood);
  return judged.sort((a, b) => order(b) - order(a));
}

/** Fly to a candidate and hover above it. */
export async function confirmCandidate({ drone, companion, id, altitude = 6 }) {
  const candidates = await companion.searchCandidates();
  const found = candidates.find((c) => c.id === Number(id));
  if (!found) throw new Error(`No candidate ${id}; there are ${candidates.map((c) => c.id).join(', ') || 'none'}`);
  await drone.flyToLocation(found.latitude, found.longitude, altitude);
  return { status: 'GOING_TO_CANDIDATE', id: found.id, northMeters: found.north_meters, eastMeters: found.east_meters };
}
