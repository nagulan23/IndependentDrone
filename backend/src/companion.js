// Client for the companion computer's vision node on drone-vm.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class CompanionClient {
  constructor(
    baseUrl = 'http://192.168.64.3:8090',
    { padUrl = 'http://192.168.64.3:8091', carUrl = 'http://192.168.64.3:8092', guardUrl = 'http://192.168.64.3:8093', searchUrl = 'http://192.168.64.3:8094', videoUrl = 'http://192.168.64.3:8095', maxAgeMs = 3000, pollMs = 250 } = {},
  ) {
    this.baseUrl = baseUrl;
    this.padUrl = padUrl;
    this.carUrl = carUrl;
    this.guardUrl = guardUrl;
    this.searchUrl = searchUrl;
    this.videoUrl = videoUrl;
    this.maxAgeMs = maxAgeMs;
    this.pollMs = pollMs;
  }

  async _get(baseUrl, path) {
    let res;
    try {
      res = await fetch(`${baseUrl}${path}`, { signal: AbortSignal.timeout(2000) });
    } catch (error) {
      throw new Error(`Companion computer not reachable at ${baseUrl}`);
    }
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `Companion replied ${res.status}`);
    return data;
  }

  async _post(baseUrl, path, body) {
    let res;
    try {
      res = await fetch(`${baseUrl}${path}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {}), signal: AbortSignal.timeout(5000),
      });
    } catch (error) {
      throw new Error(`Companion computer not reachable at ${baseUrl}`);
    }
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `Companion replied ${res.status}`);
    return data;
  }

  startSearch(params) { return this._post(this.searchUrl, '/search/start', params); }
  stopSearch() { return this._post(this.searchUrl, '/search/stop'); }

  /** End a sweep, if one is being flown, without the hover it normally ends in. True if there was one. */
  async endSweep() {
    if ((await this.searchStatus()).state !== 'searching') return false;
    await this._post(this.searchUrl, '/search/stop', { hold: false });
    return true;
  }

  /** Hand the browser's WebRTC offer to the drone's video node; resolves with its answer. */
  videoOffer(offer) { return this._post(this.videoUrl, '/video/offer', offer); }

  searchStatus() { return this._get(this.searchUrl, '/search'); }
  async searchCandidates() { return (await this._get(this.searchUrl, '/candidates')).candidates; }

  /** A candidate's best frame, with the candidate marked, as JPEG bytes. */
  candidateFrame(id) { return this._picture(id, '.jpg'); }

  /** The same moment cut out around the candidate, with nothing drawn on it. */
  candidateCrop(id) { return this._picture(id, '/crop.jpg'); }

  async _picture(id, kind) {
    const res = await fetch(`${this.searchUrl}/candidates/${Number(id)}${kind}`, { signal: AbortSignal.timeout(3000) });
    if (!res.ok) throw new Error(`No frame for candidate ${id}`);
    return Buffer.from(await res.arrayBuffer());
  }

  /** Poll a result until `accept` returns null (good) instead of a reason. Throws the last reason. */
  async _waitFor(what, baseUrl, path, accept, timeoutMs) {
    const end = Date.now() + timeoutMs;
    let reason = 'no answer yet';
    do {
      try {
        const m = await this._get(baseUrl, path);
        if (m.age_ms > this.maxAgeMs) reason = 'camera frames have stopped';
        else {
          reason = accept(m);
          if (reason === null) return m;
        }
      } catch (error) {
        reason = error.message;
      }
      await sleep(this.pollMs);
    } while (Date.now() < end);
    throw new Error(`${what}: ${reason}`);
  }

  /** The obstacle guard's state: clear or blocked, the nearest return ahead, the last stop. */
  guard() {
    return this._get(this.guardUrl, '/guard');
  }

  /** Latest report from the car tracker: where the red car is, if seen. */
  car() {
    return this._get(this.carUrl, '/car');
  }

  /** Wait for a fresh, stable measurement. */
  measure(timeoutMs = 15000) {
    return this._waitFor('Measurement failed', this.baseUrl, '/measurement',
      (m) => (m.stable ? null : m.reason || 'the estimate has not settled'), timeoutMs);
  }

  /** Wait until the landing pad is in the downward camera's view. */
  findPad(timeoutMs = 10000) {
    return this._waitFor('Cannot land on the pad', this.padUrl, '/pad',
      (p) => (p.detected ? null : 'no landing pad in view'), timeoutMs);
  }
}
