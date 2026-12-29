// Phase 6 check: a person's session on the real page, in a real browser, with the real models.
// Everything is typed or clicked in the page and read from the page; Gazebo's true positions and
// the backend's own telemetry are the reference. scripts/phase6_check.sh runs this.
import { execFileSync, spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
import { api, PORT, runCheck, sleep, waitFor } from './check_harness.js';

const PAGE_PORT = process.env.CHECK_PAGE_PORT || '3100';
const FIND_VAN = 'Take off to 8 meters, then find the white van. Search the area from 15 to 35 m north and from 5 m west to 25 m east at 8 meters.';
const EMPTY_SEARCH = 'Search the area from 10 to 30 m north and from 40 m west to 20 m west for something red at 8 meters.';
const onVm = (command) => execFileSync('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', 'drone-vm',
  `cd ~/IndependentDrone/simulation && timeout 40 ${command}`], { timeout: 60000, encoding: 'utf8' }).trim().split(/\s+/).map(Number);

const server = spawn('npx', ['vite', 'preview', '--port', PAGE_PORT, '--strictPort'], {
  cwd: fileURLToPath(new URL('.', import.meta.url)), stdio: 'ignore', detached: true,
  env: { ...process.env, BACKEND_URL: `http://127.0.0.1:${PORT}` },
});
let browser;
process.on('exit', () => {
  browser?.process?.()?.kill();
  try { process.kill(-server.pid); } catch { /* already gone */ }
});

/** Ask the VM again when the first answer is slow: the Mac is short of memory while the models run. */
const askVm = (command) => { try { return onVm(command); } catch { return onVm(command); } };
const need = (ok, message) => { if (!ok) throw new Error(message); };

runCheck(async () => {
  browser = await chromium.launch({ channel: 'chrome' });
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 }, deviceScaleFactor: 2 });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  for (let i = 0; ; i++) {
    try { await page.goto(`http://localhost:${PAGE_PORT}`); break; } catch (e) { if (i > 20) throw e; await sleep(250); }
  }
  const text = (id) => page.getByTestId(id).innerText();
  const mission = (state, timeout) => page.locator(`[data-testid=mission][data-state=${state}]`).waitFor({ timeout });
  // The page's own box starts missions in words (phase 16 checks those). This is the older way, in steps, whose results the page still shows.
  const send = async (prompt) => { api('POST', '/api/ai/dispatch', { prompt }).catch(() => {}); await sleep(300); };
  const press = (name) => page.getByRole('button', { name, exact: true }).click();

  // 1. Real telemetry and moving video, before anything flies.
  await page.getByText('Drone connected').waitFor({ timeout: 10000 });
  need(!(await page.innerText('body')).includes('12.4'), 'the made-up 12.4 m is still on the page');
  const picture = () => page.getByTestId('video').evaluate((v) => {
    const c = Object.assign(document.createElement('canvas'), { width: 64, height: 48 });
    const g = c.getContext('2d');
    g.drawImage(v, 0, 0, 64, 48);
    const grey = [...g.getImageData(0, 0, 64, 48).data].filter((_, i) => i % 4 === 1);
    const mean = grey.reduce((a, b) => a + b) / grey.length;
    return { frames: v.getVideoPlaybackQuality().totalVideoFrames, width: v.videoWidth,
      contrast: Math.sqrt(grey.reduce((a, b) => a + (b - mean) ** 2, 0) / grey.length) };
  });
  await page.waitForFunction(() => document.querySelector('video').getVideoPlaybackQuality().totalVideoFrames > 5, null, { timeout: 20000 });
  const before = await picture();
  await sleep(4000);
  const after = await picture();
  const fps = (after.frames - before.frames) / 4;
  console.log(`[1] connected; video ${after.width} px wide, ${fps.toFixed(1)} frames a second, contrast ${after.contrast.toFixed(0)}`);
  need(fps >= 5, 'the video does not keep moving');
  need(after.contrast > 3, 'the video is one flat colour');

  // 2. One typed command; the page follows the flight.
  const started = Date.now();
  await send(FIND_VAN);
  await mission('running', 60000);
  await waitFor('8 m', (t) => t.relativeAltitudeMeters > 7, 60000);
  const [shown, real] = [parseFloat(await text('altitude')), (await api('GET', '/api/drone/telemetry')).relativeAltitudeMeters];
  need(Math.abs(shown - real) < 1.5, `the page shows ${shown} m, the drone is at ${real} m`);
  await page.getByText(/^Leg \d+ of \d+/).waitFor({ timeout: 30000 });
  await page.screenshot({ path: '/tmp/dashboard_sweep.png' });
  await mission('done', 240000);
  console.log(`[2] "find the white van" done in ${((Date.now() - started) / 1000).toFixed(0)} s; the page showed ${shown} m at ${real.toFixed(1)} m`);

  // 3. The pictures, ranked by the vision model.
  const [ve, vn] = askVm('./phase5_objects.sh --truth');
  await sleep(200); // askVm blocks this script; the backend may have closed the idle connection meanwhile, and fetch must notice
  const { search } = await api('GET', '/api/drone/mission'); // what the backend ranked
  const candidates = search.candidates;
  const cards = page.getByTestId('candidate');
  await page.waitForFunction(() => [...document.querySelectorAll('[data-testid=candidate] img')].every((i) => i.complete));
  const list = await cards.evaluateAll((all) => all.map((c) => ({
    id: Number(c.dataset.id), width: c.querySelector('img')?.naturalWidth || 0, words: c.innerText.split('\n').filter(Boolean).slice(0, 3).join(', '),
  })));
  for (const c of list) console.log(`    #${c.id}: ${c.words}`);
  need(list.length === candidates.length && list.length >= 2, `${list.length} pictures on the page, ${candidates.length} candidates`);
  need(list.map((c) => c.id).join() === candidates.map((c) => c.id).join(), 'the page shows the candidates in another order than the backend ranked them');
  const words = { likely: 'Likely', possible: 'Possible', unlikely: 'Unlikely' };
  need(list.every((c, i) => c.words.includes(words[candidates[i].vision.verdict])), 'a verdict on the page differs from the backend\'s');
  need(list.every((c) => c.width > 0), 'a picture did not load');
  const first = candidates.find((c) => c.id === list[0].id);
  const off = Math.hypot(first.east_meters - ve, first.north_meters - vn);
  need(off < 2, `the first picture is ${off.toFixed(1)} m from the van`);
  // How sure the vision model is of the van changes from run to run (0.02 to 0.58 on the same
  // scene); Phase 5's check owns that. This one needs the van ranked first and shown as ranked.
  await page.screenshot({ path: '/tmp/dashboard_results.png', fullPage: true });
  console.log(`[3] ${list.length} pictures, the van first`);

  // 4. The person confirms, and only then the drone goes there.
  const distance = () => { const [e, n] = askVm('./phase4_car.sh --truth'); return Math.hypot(e - ve, n - vn); };
  const apart = distance();
  await cards.first().getByRole('button').click();
  let near = apart;
  for (let i = 0; i < 20 && near > 1.5; i++) { await sleep(1500); near = distance(); }
  console.log(`[4] confirmed: ${apart.toFixed(1)} m from the van before, ${near.toFixed(2)} m after`);
  need(near <= 1.5, 'the drone did not go to the confirmed van');

  // 5. Stop, then Land, in the middle of a sweep the drone flies by itself.
  const sweeping = async () => {
    await send(EMPTY_SEARCH);
    await page.getByText(/^Leg [2-9] of \d+/).waitFor({ timeout: 60000 });
  };
  await sweeping();
  await press('Stop');
  await mission('stopped', 5000);
  await waitFor('standing still', (t) => t.flightMode === 'HOLD' && t.groundSpeedMetersPerSecond < 0.3, 10000);
  await sleep(4000);
  const held = await api('GET', '/api/drone/telemetry');
  need(held.flightMode === 'HOLD' && held.groundSpeedMetersPerSecond < 0.3, `it moved on after Stop: ${JSON.stringify(held)}`);
  console.log(`[5] Stop ended the sweep; still holding at ${held.relativeAltitudeMeters.toFixed(1)} m after 4 s`);
  await sweeping();
  await press('Land');
  await mission('stopped', 5000);
  await waitFor('landing mode', (t) => t.flightMode === 'LAND', 5000);
  await waitFor('landed with the motors off', (t) => !t.isArmed, 60000);
  await page.waitForFunction(() => document.querySelector('[data-testid=armed]').innerText === 'Off');
  console.log('[6] Land ended the sweep; landed, and the page says the motors are off');
  need(errors.length === 0, `errors in the page: ${errors.join('; ')}`);
  await browser.close();
}, { timeoutMs: 560000 });
