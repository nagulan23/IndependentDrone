// One flying job at a time, watched by the dashboard and interruptible by the operator.
//
// A mission is a list of steps (from a typed command, or one button). While it runs, every
// drone and companion call it makes goes through `stoppable`, so once the operator presses Stop,
// Land or Return the mission cannot send the drone anything more.
import { EventEmitter } from 'node:events';

export class Busy extends Error {}
export class Interrupted extends Error {}

/** A view of `target` whose methods refuse to run once `signal` is aborted, nested calls included. */
export function stoppable(target, signal) {
  return new Proxy(target, {
    get(object, name, receiver) {
      const value = Reflect.get(object, name, receiver);
      if (typeof value !== 'function') return value;
      return (...args) => {
        if (signal.aborted) throw new Interrupted(signal.reason);
        return value.apply(receiver, args); // `this` stays the proxy: inner calls are checked too
      };
    },
  });
}

/** Emits 'change' with a snapshot whenever something the dashboard shows has changed. */
export class MissionControl extends EventEmitter {
  constructor({ drone, companion }) {
    super();
    this.drone = drone;
    this.companion = companion;
    this.current = null;
    this.search = null; // the last search and its candidates; kept when other missions follow
    this.nextId = 1;
    this.abort = null;
  }

  get busy() { return this.abort !== null; }

  snapshot() { return { mission: this.current, search: this.search }; }

  _changed() { this.emit('change', this.snapshot()); }

  /**
   * Run one mission. `plan` returns the steps ([{tool, args}]); `execute(step, tools)` runs one,
   * with stoppable drone and companion in `tools`. Resolves with { steps, results }; throws the
   * first error. Refuses to start while another mission runs.
   */
  async run({ prompt, plan, execute }) {
    if (this.busy) throw new Busy('The drone is busy with another task. Stop it first.');
    this.abort = new AbortController();
    const { signal } = this.abort;
    const mission = {
      id: this.nextId++, prompt, state: 'planning', steps: [], error: null, startedAt: Date.now(), endedAt: null,
    };
    this.current = mission;
    this._changed();
    // End at once when interrupted. Work still waiting for a model or a timer finishes unseen,
    // and cannot fly anything.
    const interrupted = new Promise((_, reject) => {
      signal.addEventListener('abort', () => reject(new Interrupted(signal.reason)), { once: true });
    });
    interrupted.catch(() => {});
    const results = [];
    let step = null;
    try {
      const planned = await Promise.race([plan(), interrupted]);
      mission.steps = planned.map(({ tool, args }) => ({ tool, args, state: 'waiting', progress: null, result: null }));
      mission.state = 'running';
      for (step of mission.steps) {
        const running = step;
        running.state = 'running';
        this._changed();
        const tools = {
          drone: stoppable(this.drone, signal),
          companion: stoppable(this.companion, signal),
          onProgress: (progress) => this._progress(mission, running, progress),
        };
        running.result = await Promise.race([execute(running, tools), interrupted]);
        running.state = 'done';
        results.push(running.result);
        if (running.tool === 'searchArea') this._keepSearch(mission, running.result);
      }
      mission.state = 'done';
      return { steps: planned, results };
    } catch (error) {
      // Whatever a step threw after an interruption, the interruption is the reason.
      const stopped = signal.aborted;
      mission.state = stopped ? 'stopped' : 'failed';
      mission.error = stopped ? signal.reason : error.message;
      if (step && step.state === 'running') step.state = mission.state;
      if (this.search?.missionId === mission.id) this.search.state = mission.state;
      throw stopped ? new Interrupted(signal.reason) : error;
    } finally {
      mission.endedAt = Date.now();
      this.abort = null;
      this._changed();
    }
  }

  _progress(mission, step, progress) {
    if (mission !== this.current || mission.endedAt) return;
    step.progress = progress;
    if (step.tool === 'searchArea') {
      this.search = {
        missionId: mission.id, startedAt: mission.startedAt, target: step.args.target || step.args.colour, state: progress.phase,
        candidates: progress.candidates || [],
      };
    }
    this._changed();
  }

  _keepSearch(mission, result) {
    this.search = {
      missionId: mission.id, startedAt: mission.startedAt, target: result.target || result.colour,
      state: result.status, candidates: result.candidates,
    };
  }

  /**
   * The operator takes over: end the mission and fly `command` (land, hold, return) instead.
   * The command goes out at once. A sweep is flown by the drone itself, which would send its next
   * waypoint over ours, so it is ended as well and the command is then repeated.
   */
  async takeOver(reason, command, { settleMs = 200 } = {}) {
    this.abort?.abort(reason);
    const [first, wasSweeping] = await Promise.allSettled([command(), this.companion.endSweep()]);
    if (wasSweeping.status === 'fulfilled' && wasSweeping.value) {
      await new Promise((r) => setTimeout(r, settleMs));
      return command();
    }
    if (first.status === 'rejected') throw first.reason;
    return first.value;
  }
}
