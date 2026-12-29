import { useState } from 'react';
import { count, place, verdict } from './describe.js';

const TONES = {
  likely: 'text-emerald-300', possible: 'text-amber-300', unlikely: 'text-zinc-400', none: 'text-zinc-400',
};

function Candidate({ candidate, search, rank, canGo, onGo }) {
  const [missing, setMissing] = useState(false);
  const { label, tone, percent } = verdict(candidate, search.state);
  return (
    <li data-testid="candidate" data-id={candidate.id} className={tone === 'unlikely' ? 'opacity-70' : ''}>
      <div className="aspect-[4/3] overflow-hidden rounded-md bg-zinc-900">
        {missing ? <p className="grid h-full place-items-center text-sm text-zinc-400">The picture is gone</p> : (
          <img
            src={`/api/drone/search/candidates/${candidate.id}/frame?search=${search.startedAt}`} onError={() => setMissing(true)}
            alt={`Candidate ${candidate.id}, marked in the drone's picture`} className="h-full w-full object-cover"
          />
        )}
      </div>
      <p className="mt-2 flex items-baseline justify-between gap-2">
        <span className={`font-medium ${TONES[tone]}`}>{rank && `${rank}. `}{label}</span>
        {percent && <span className="text-sm tabular-nums text-zinc-400">{percent}</span>}
      </p>
      <p className="text-sm text-zinc-400">{place(candidate)}, seen {candidate.sightings} times{candidate.views ? `, then from ${count(candidate.views, 'side')}` : ''}</p>
      <button
        type="button" disabled={!canGo} onClick={() => onGo(candidate.id)}
        className="mt-2 w-full rounded border border-zinc-700 px-3 py-2 text-sm hover:border-sky-400 hover:text-sky-300 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:text-zinc-500"
      >
        This is it, hover above it
      </button>
    </li>
  );
}

/** What the last search found, likeliest first. The drone goes to one only when a person says so. */
export default function Candidates({ search, canGo, onGo }) {
  if (!search) return null;
  const { candidates, state } = search;
  const over = !['preparing', 'sweeping', 'judging', 'verifying'].includes(state);
  return (
    <section aria-label="Search results" className="border-t border-zinc-800 pt-6">
      <h2 className="text-lg font-medium">Search for {search.target}</h2>
      {candidates.length === 0 ? (
        <p className="mt-1 text-sm text-zinc-400">{over ? 'Nothing was found in this area.' : 'Pictures appear here when the sweep is finished.'}</p>
      ) : (
        <ul className="mt-4 grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-6">
          {candidates.map((c, i) => (
            <Candidate key={`${search.startedAt}-${c.id}`} candidate={c} search={search} rank={over && c.vision ? i + 1 : null} canGo={canGo} onGo={onGo} />
          ))}
        </ul>
      )}
    </section>
  );
}
