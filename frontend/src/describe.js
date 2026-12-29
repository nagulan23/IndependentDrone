// Turns the backend's steps, results and numbers into words for the operator. No React in here.
const metres = (v, digits = 1) => `${Number(v).toFixed(digits)} m`;

export const NONE = '–';

/** A telemetry number, or a dash when it is unknown or the drone is not connected. */
export function reading(value, digits, unit = '') {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(digits).replace(/^-(0\.?0*)$/, '$1')}${unit}` : NONE;
}

/** The area as the planner understood it, so a person can see when it misread the command. */
export function area({ north_min: south, north_max: north, east_min: west, east_max: east }) {
  const span = (from, to, plus, minus) => {
    if (from >= 0) return `${from} to ${to} m ${plus}`;
    if (to <= 0) return `${-to} to ${-from} m ${minus}`;
    return `${-from} m ${minus} to ${to} m ${plus}`;
  };
  return `${span(south, north, 'north', 'south')} and ${span(west, east, 'east', 'west')}`;
}

export function stepTitle({ tool, args = {} }) {
  switch (tool) {
    case 'takeoff': return `Take off to ${metres(args.altitude ?? 5, 0)}`;
    case 'land': return 'Land here';
    case 'flyTo': return `Fly to ${reading(args.latitude, 5)}, ${reading(args.longitude, 5)}`;
    case 'returnToLaunch': return 'Return to launch';
    case 'searchArea': return `Search for ${args.target || args.colour}${args.area ? `, ${area(args.area)}` : ''}`;
    case 'hoverOverCar': return args.followSeconds ? `Follow the red car for ${args.followSeconds} s` : 'Hover over the red car';
    case 'landOnPad': return 'Land on the pad';
    case 'measureTarget': return `Measure the ${args.target_object || 'tree'}`;
    case 'goToCandidate': return `Hover above candidate ${args.id}`;
    default: return tool;
  }
}

export const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** One line on how a step is going or how it ended; empty when there is nothing to add. */
export function stepDetail({ state, progress, result }) {
  if (result) {
    switch (result.status) {
      case 'TAKEOFF_INITIATED': return `Climbing to ${metres(result.altitude, 0)}`;
      case 'TARGET_MEASURED': return `${metres(result.estimatedHeightMeters)} tall, ${metres(result.distanceMeters)} away`;
      case 'HOVERING_OVER_CAR': return `${metres(result.offsetMeters)} from the car's centre`;
      case 'SEARCH_FINISHED': return `Found ${count(result.candidates.length, 'candidate')}`;
      case 'SEARCH_BLOCKED':
      case 'SEARCH_STOPPED': return `Ended early: ${result.reason}. Found ${count(result.candidates.length, 'candidate')}`;
      default: return '';
    }
  }
  if (state !== 'running' || !progress) return '';
  if (progress.phase === 'preparing') return 'Climbing and pointing the camera';
  if (progress.phase === 'sweeping') return `Leg ${progress.waypoint} of ${progress.waypoints}, ${count(progress.seen ?? 0, 'thing')} seen so far`;
  if (progress.phase === 'verifying') return 'Looking at the best ones from several sides';
  if (progress.phase === 'judging') return `Looking at picture ${Math.min(progress.judged + 1, progress.total)} of ${progress.total}`;
  return '';
}

/** The vision model's opinion of a candidate. `tone` picks the colour. */
export function verdict(candidate, state) {
  const { vision } = candidate;
  if (!vision) return { label: state === 'judging' ? 'Waiting for the vision model' : 'Not judged', tone: 'none', percent: null };
  if (vision.error) return { label: 'Could not be judged', tone: 'possible', percent: null };
  const label = { likely: 'Likely', possible: 'Possible', unlikely: 'Unlikely' }[vision.verdict];
  const percent = vision.likelihood * 100;
  return { label, tone: vision.verdict, percent: percent > 0 && percent < 1 ? 'under 1%' : `${Math.round(percent)}%` };
}

/** Where a thing is, in words: metres from the launch point. */
export function place({ north_meters: north, east_meters: east }) {
  return `${metres(Math.abs(north), 0)} ${north < 0 ? 'south' : 'north'}, ${metres(Math.abs(east), 0)} ${east < 0 ? 'west' : 'east'}`;
}

export function guardText(guard) {
  if (!guard) return NONE;
  if (guard.state === 'clear') return 'Clear';
  if (guard.state === 'blocked' && guard.blocked && guard.blocked.obstacle_meters == null) return `Stopped: ${guard.blocked.reason}`;
  if (guard.state === 'blocked') return guard.blocked ? `Stopped, ${metres(guard.blocked.obstacle_meters)} ahead` : 'Stopped';
  return 'No lidar';
}

/** What a mission given in words is at. */
export function missionStatus({ state, doing }) {
  const words = {
    planning: 'Working out a plan', rehearsing: 'Trying the plan on a stand-in drone', flying: doing || 'Flying',
    asking: 'Waiting for your answer', redeciding: 'Working out a new plan', reporting: 'Writing the report',
  };
  return words[state] ?? state;
}

/** The report's first line is the answer, its last the facts that code added. */
export function reportParts(report) {
  if (!report) return null;
  const [answer, ...rest] = report.split('\n');
  const facts = rest.length > 1 ? rest.pop() : '';
  return { answer: answer.charAt(0).toUpperCase() + answer.slice(1), text: rest.join('\n'), facts };
}

const EVENT_WORDS = {
  found: 'Found: ', told: 'Drone: ', asked: 'Drone: ', answered: 'You: ', user_message: 'You: ', blocked: 'Stopped by an obstacle: ', battery_low: 'Battery low: ',
  battery_return: 'Going home: ', limit_used: 'Limit reached: ', surprise: 'Something was not as expected: ', checkpoint: 'Planning again: ', error: 'The plan stopped: ',
};

/** One line for an event, or null when the report says it already. */
export function eventText({ kind, note }) {
  if (kind === 'answered' && note.startsWith('Nobody answered')) return note;
  return kind in EVENT_WORDS ? EVENT_WORDS[kind] + note : null;
}
