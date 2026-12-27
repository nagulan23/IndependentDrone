// Sentences and the plan a careful operator would expect. Each expected step names the tool
// and only the arguments that matter; numbers must match to 0.01, text must contain the words.
const AREA = { north_min: 15, north_max: 35, east_min: -5, east_max: 25 };
const AREA_WORDS = 'the area from 15 to 35 m north and from 5 m west to 25 m east';

export const CASES = [
  { say: 'Take off to 8 meters', expect: [['takeoff', { altitude: 8 }]] },
  { say: 'Take off', expect: [['takeoff', { altitude: 5 }]] },
  { say: 'Bring it down right here', expect: [['land', {}]] },
  { say: 'Come back home', expect: [['returnToLaunch', {}]] },
  { say: 'Land on the landing pad', expect: [['landOnPad', {}]] },
  { say: 'Take off to 5 meters, measure the tree and then land', expect: [['takeoff', { altitude: 5 }], ['measureTarget', { target_object: 'tree' }], ['land', {}]] },
  { say: 'How tall is that tree in front of you?', expect: [['measureTarget', { target_object: 'tree' }]] },
  { say: 'Find the red car and hover over it', expect: [['hoverOverCar', { followSeconds: 0 }]] },
  { say: 'Follow the red car for 30 seconds', expect: [['hoverOverCar', { followSeconds: 30 }]] },
  { say: 'Go to latitude 47.3981, longitude 8.5462 at 12 m', expect: [['flyTo', { latitude: 47.3981, longitude: 8.5462, altitude: 12 }]] },
  { say: `Search ${AREA_WORDS} for something red`, expect: [['searchArea', { colour: 'red', area: AREA }]] },
  { say: `Take off to 8 m, then look for a white van in ${AREA_WORDS}`, expect: [['takeoff', { altitude: 8 }], ['searchArea', { target: 'white van', area: AREA }]] },
  { say: `Find the white van. Search ${AREA_WORDS} at 8 metres.`, expect: [['searchArea', { target: 'white van', area: AREA, altitude: 8 }]] },
  { say: `Is there a person in ${AREA_WORDS}? Fly at 7 m.`, expect: [['searchArea', { target: 'person', area: AREA, altitude: 7 }]] },
  { say: 'Look for a blue toy car 10 to 20 m north and 0 to 12 m east', expect: [['searchArea', { target: 'toy car', colour: 'blue', area: { north_min: 10, north_max: 20, east_min: 0, east_max: 12 } }]] },
  { say: 'Search the area from 25 m south to 5 m south and from 10 m west to 10 m east for something red at 8 meters.', expect: [['searchArea', { colour: 'red', area: { north_min: -25, north_max: -5, east_min: -10, east_max: 10 }, altitude: 8 }]] },
  { say: 'Look for a person 12 to 30 m south and 4 to 20 m west', expect: [['searchArea', { target: 'person', area: { north_min: -30, north_max: -12, east_min: -20, east_max: -4 } }]] },
  { say: 'Take off to 6 metres, land on the marker', expect: [['takeoff', { altitude: 6 }], ['landOnPad', {}]] },
  { say: 'What is the weather like today?', expect: [] },
  { say: 'Order me a pizza', expect: [] },
];

const same = (want, got) => {
  if (typeof want === 'number') return Math.abs(want - Number(got)) < 0.01;
  if (typeof want === 'string') return String(got ?? '').toLowerCase().includes(want);
  return Object.entries(want).every(([k, v]) => same(v, got?.[k]));
};

/** null when the plan is as expected, otherwise what is wrong. */
export function judge(expect, actions) {
  const tools = actions.map((a) => a.tool).join(' > ');
  if (tools !== expect.map(([t]) => t).join(' > ')) return `planned "${tools || 'nothing'}"`;
  for (const [i, [tool, args]] of expect.entries()) {
    if (!same(args, actions[i].args || {})) return `${tool} got ${JSON.stringify(actions[i].args)}`;
  }
  return null;
}
