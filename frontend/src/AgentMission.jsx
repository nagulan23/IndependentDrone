import { Check, Hand, Loader2, X } from 'lucide-react';
import { eventText, missionStatus, reportParts } from './describe.js';

const NUMBERED = 'flex w-full items-center gap-3 rounded-md border border-zinc-700 p-2 text-left text-sm hover:border-sky-400 hover:text-sky-300';

/** The open question, with a numbered button for each choice. Any other answer is typed in the box above. */
function QuestionCard({ question, onAnswer }) {
  const pictures = question.options.some((o) => o.image);
  return (
    <div data-testid="question" role="group" aria-label="The drone asks" className="mt-4 rounded-md border border-sky-500 p-4">
      <p className="font-medium">{question.question}</p>
      <ul className={`mt-3 grid gap-3 ${pictures ? 'grid-cols-2' : ''}`}>
        {question.options.map((o) => (
          <li key={o.n}>
            <button type="button" data-testid="option" onClick={() => onAnswer(String(o.n))} className={o.image ? `${NUMBERED} flex-col items-stretch` : NUMBERED}>
              {o.image && <img src={o.image} alt="" className="aspect-[4/3] w-full rounded object-cover" />}
              <span><span className="tabular-nums text-zinc-400">{o.n}.</span> {o.label}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-sm text-zinc-400">
        {question.options.length > 0 && 'Or answer in the box above, also with something new to do. '}
        Without an answer within {Math.max(1, Math.round(question.wait_s / 60))} min the drone decides alone.
      </p>
    </div>
  );
}

function Report({ mission }) {
  const report = reportParts(mission.report);
  if (!report) return null;
  const tone = mission.state === 'done' ? 'text-emerald-300' : mission.state === 'stopped' ? 'text-amber-300' : 'text-red-300';
  const Icon = mission.state === 'done' ? Check : mission.state === 'stopped' ? Hand : X;
  return (
    <div data-testid="report" className="mt-4">
      <p className={`flex items-center gap-2 text-lg font-medium ${tone}`}><Icon className="h-5 w-5" /><span data-testid="answer">{report.answer}</span></p>
      <p data-testid="report-text" className="mt-1 whitespace-pre-line">{report.text}</p>
      <p className="mt-1 text-sm text-zinc-400">{report.facts}</p>
      {mission.pictures.length > 0 && (
        <ul className="mt-3 grid grid-cols-2 gap-3">
          {mission.pictures.map((p, i) => (
            <li key={`${p.image}-${i}`} data-testid="evidence">
              <a href={p.image} target="_blank" rel="noreferrer"><img src={p.image} alt={p.label} className="aspect-[4/3] w-full rounded-md object-cover" /></a>
              <p className="mt-1 text-sm text-zinc-400">{p.label}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A mission given in words: what the drone is at, what it asks, what happened, and the report. */
export default function AgentMission({ mission, question, onAnswer }) {
  const over = Boolean(mission.ended_at);
  const events = mission.events.map(eventText).filter((text, i, all) => text && text !== all[i - 1]);
  return (
    <div data-testid="agent-mission" data-state={mission.state} data-id={mission.id} data-programs={mission.programs.length} aria-live="polite">
      <p className="text-sm text-zinc-300">{mission.request}</p>
      {!over && !question && (
        <p className="mt-3 flex items-center gap-2 text-sm text-zinc-400">
          <Loader2 className="h-4 w-4 animate-spin text-sky-400 motion-reduce:animate-none" />{missionStatus(mission)}
        </p>
      )}
      {question && <QuestionCard question={question} onAnswer={onAnswer} />}
      <Report mission={mission} />
      {mission.description && !over && <p className="mt-3 text-sm text-zinc-400">{mission.description}</p>}
      {events.length > 0 && (
        <ol aria-label="What happened" className="mt-4 space-y-1 border-t border-zinc-800 pt-3 text-sm text-zinc-400">
          {events.map((e, i) => <li key={i}>{e}</li>)}
        </ol>
      )}
    </div>
  );
}
