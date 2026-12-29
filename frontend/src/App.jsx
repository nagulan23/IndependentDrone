import { useMemo, useState } from 'react';
import { Check, CircleDashed, Hand, Home, Loader2, PlaneLanding, PlaneTakeoff, X } from 'lucide-react';
import AgentMission from './AgentMission.jsx';
import Candidates from './Candidates.jsx';
import LiveVideo from './LiveVideo.jsx';
import { guardText, reading, reportParts, stepDetail, stepTitle } from './describe.js';
import { useBackend, useCommand, useHistory } from './useBackend.js';

const EXAMPLES = [
  'I lost my red toy car. Look for it from 11 to 19 m north and from 1 to 10 m east.',
  'How tall is the tree in front of you?',
];
const STATE_ICONS = {
  waiting: <CircleDashed className="h-4 w-4 text-zinc-600" />,
  running: <Loader2 className="h-4 w-4 animate-spin text-sky-400 motion-reduce:animate-none" />,
  done: <Check className="h-4 w-4 text-emerald-400" />,
  failed: <X className="h-4 w-4 text-red-400" />,
  stopped: <Hand className="h-4 w-4 text-amber-400" />,
};

function Telemetry({ drone, guard }) {
  const cells = [
    ['Height', reading(drone?.relativeAltitudeMeters, 1, ' m'), 'altitude'],
    ['Speed', reading(drone?.groundSpeedMetersPerSecond, 1, ' m/s')],
    ['Heading', reading(drone?.headingDegrees, 0, '°')],
    ['Battery', reading(drone?.batteryRemainingPercent, 0, '%'), 'battery'],
    ['Mode', drone?.flightMode ?? '–', 'mode'],
    ['Motors', drone ? (drone.isArmed ? 'Armed' : 'Off') : '–', 'armed'],
    ['Obstacle guard', guardText(guard)],
    ['Position', drone?.latitude ? `${reading(drone.latitude, 5)}, ${reading(drone.longitude, 5)}` : '–'],
  ];
  return (
    <dl aria-label="Telemetry" className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
      {cells.map(([name, value, id]) => (
        <div key={name}>
          <dt className="text-sm text-zinc-400">{name}</dt>
          <dd data-testid={id} className="text-lg tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Mission({ mission }) {
  if (!mission) return <p className="text-sm text-zinc-400">No task yet.</p>;
  return (
    <div data-testid="mission" data-state={mission.state} aria-live="polite">
      <p className="text-sm text-zinc-300">{mission.prompt}</p>
      {mission.state === 'planning' && <p className="mt-3 flex items-center gap-2 text-sm text-zinc-400">{STATE_ICONS.running} Working out the steps</p>}
      {mission.state === 'done' && mission.steps.length === 0 && <p className="mt-3 text-sm text-amber-300">I found nothing to fly in that. Try naming an action.</p>}
      <ol className="mt-3 space-y-2">
        {mission.steps.map((step, i) => (
          <li key={i} className="flex gap-3">
            <span className="mt-0.5" title={step.state}>{STATE_ICONS[step.state]}</span>
            <span className={step.state === 'waiting' ? 'text-zinc-500' : ''}>
              {stepTitle(step)}
              {stepDetail(step) && <span className="block text-sm text-zinc-400">{stepDetail(step)}</span>}
            </span>
          </li>
        ))}
      </ol>
      {mission.error && <p className={`mt-3 text-sm ${mission.state === 'stopped' ? 'text-amber-300' : 'text-red-300'}`}>{mission.error}</p>}
    </div>
  );
}

function Override({ icon: Icon, children, className, ...props }) {
  return (
    <button type="button" {...props} className={`flex items-center gap-2 rounded px-4 py-2 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-40 ${className}`}>
      <Icon className="h-4 w-4" />{children}
    </button>
  );
}

export default function App() {
  const { online, drone, guard, mission, search, agent } = useBackend();
  // Two kinds of task: missions in words, and single steps from the buttons. The page shows the later one.
  const inWords = agent.mission && agent.mission.started_at >= (mission?.startedAt ?? 0);
  const latest = useMemo(() => (inWords
    ? { startedAt: agent.mission.started_at, state: agent.mission.state, prompt: agent.mission.request, detail: reportParts(agent.mission.report)?.text }
    : mission && { startedAt: mission.startedAt, state: mission.state, prompt: mission.prompt, detail: mission.steps.map(stepDetail).filter(Boolean).at(-1) }
  ), [inWords, agent.mission, mission]);
  const history = useHistory(latest);
  const { problem, send, dismiss } = useCommand();
  const [prompt, setPrompt] = useState('');

  const talking = Boolean(agent.mission && !agent.mission.ended_at); // what is typed now goes to the running mission
  const stepping = Boolean(mission && !mission.endedAt);
  const busy = talking || stepping;
  const flying = Boolean(drone?.isArmed);
  const canSend = Boolean(drone) && !stepping && prompt.trim() !== '';
  const link = !online ? ['bg-red-400', 'Backend not reachable'] : drone ? ['bg-emerald-400', 'Drone connected'] : ['bg-amber-400', 'Waiting for the drone'];

  const answer = (text) => send('/api/agent/reply', { id: agent.mission.id, text });
  const submit = async (event) => {
    event.preventDefault();
    if (!canSend) return;
    const text = prompt.trim();
    if (await (talking ? answer(text) : send('/api/agent/mission', { request: text }))) setPrompt('');
  };

  return (
    <div className="mx-auto max-w-[1400px] px-4 pb-12 sm:px-6">
      <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 bg-zinc-950 py-3">
        <p className="flex items-center gap-2 text-sm" data-testid="link">
          <span className={`h-2 w-2 rounded-full ${link[0]}`} />{link[1]}
        </p>
        <div className="flex flex-wrap gap-2">
          <Override icon={PlaneTakeoff} disabled={!drone || flying || busy} onClick={() => send('/api/drone/takeoff', { altitude: 5 })} className="border border-zinc-700 hover:border-zinc-500">Take off</Override>
          <Override icon={Home} disabled={!flying} onClick={() => send('/api/drone/rtl')} className="border border-zinc-700 hover:border-zinc-500">Return</Override>
          <Override icon={PlaneLanding} disabled={!flying} onClick={() => send('/api/drone/land')} className="border border-zinc-700 hover:border-zinc-500">Land</Override>
          <Override icon={Hand} disabled={!flying && !busy} onClick={() => send('/api/drone/stop')} className="bg-red-600 text-white hover:bg-red-500">Stop</Override>
        </div>
      </header>

      {problem && problem !== mission?.error && (
        <p role="alert" className="mt-4 flex items-start justify-between gap-4 rounded bg-red-950 px-4 py-3 text-sm text-red-200">
          {problem}
          <button type="button" onClick={dismiss} aria-label="Dismiss"><X className="h-4 w-4" /></button>
        </p>
      )}

      <main className="mt-6 space-y-8">
        <div className="grid gap-8 lg:grid-cols-[3fr_2fr]">
          <div className="space-y-6">
            <LiveVideo />
            <Telemetry drone={drone} guard={guard} />
          </div>

          <div className="space-y-8">
            <form onSubmit={submit}>
              <label htmlFor="prompt" className="text-lg font-medium">{agent.question ? 'Your answer, or something new to do' : talking ? 'Tell the drone something new' : 'What should the drone do?'}</label>
              <textarea
                id="prompt" rows="4" value={prompt} onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) submit(e); }}
                className="mt-3 w-full resize-y rounded-md border border-zinc-700 bg-zinc-900 p-3 focus:border-sky-400 focus:outline-none"
              />
              <button type="submit" disabled={!canSend} className="mt-2 w-full rounded-md bg-sky-500 py-2.5 font-medium text-zinc-950 hover:bg-sky-400 disabled:cursor-not-allowed disabled:bg-zinc-800 disabled:text-zinc-500">
                {stepping ? 'Busy with the task below' : 'Send'}
              </button>
              {!latest && (
                <div className="mt-4 space-y-2 text-sm">
                  <p className="text-zinc-400">For example:</p>
                  {EXAMPLES.map((e) => (
                    <button key={e} type="button" onClick={() => setPrompt(e)} className="block text-left text-sky-300 hover:underline">{e}</button>
                  ))}
                </div>
              )}
            </form>

            <section aria-label="Task">
              <h2 className="mb-2 text-lg font-medium">Task</h2>
              {inWords ? <AgentMission mission={agent.mission} question={agent.question} onAnswer={answer} /> : <Mission mission={mission} />}
            </section>

            {history.length > 0 && (
              <section aria-label="Earlier tasks">
                <h2 className="mb-2 text-sm text-zinc-400">Earlier</h2>
                <ul className="space-y-2 text-sm">
                  {history.map((m) => (
                    <li key={m.startedAt} className="flex gap-3">
                      <span className="mt-0.5" title={m.state}>{STATE_ICONS[m.state]}</span>
                      <span className="text-zinc-400">
                        {m.prompt}
                        {m.detail && <span className="block text-zinc-500">{m.detail}</span>}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        </div>

        <Candidates search={search} canGo={flying && !busy} onGo={(id) => send('/api/drone/search/confirm', { id })} />
      </main>
    </div>
  );
}
