// Phase 16 check: missions in words on the real page, in a real browser, with the real model and a made-up drone
// (backend/checks/agent_world.py). scripts/phase16_check.sh runs this.
import { spawn } from 'node:child_process';
import { mkdtempSync, openSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
import { api, PORT, sleep } from './check_harness.js';

const PAGE_PORT = process.env.CHECK_PAGE_PORT || '3100';
const WAIT_S = 15; // for an answer; two minutes on the real drone
const PLAN_MS = 150000; // three tries of a program
const LOG = '/tmp/phase16_gateway.log';
const missions = process.env.MISSIONS_DIR || mkdtempSync(join(tmpdir(), 'phase16_missions_'));
const log = openSync(LOG, 'w');
const backend = spawn(fileURLToPath(new URL('../.venv/bin/python', import.meta.url)), ['-m', 'checks.agent_world'], {
  cwd: fileURLToPath(new URL('../backend', import.meta.url)), stdio: ['ignore', log, log],
  env: { ...process.env, PORT, MISSIONS_DIR: missions, LONGEST_WAIT_S: String(WAIT_S) } });
const server = spawn('npx', ['vite', 'preview', '--port', PAGE_PORT, '--strictPort'], {
  cwd: fileURLToPath(new URL('.', import.meta.url)), stdio: 'ignore', detached: true, env: { ...process.env, BACKEND_URL: `http://127.0.0.1:${PORT}` } });
let browser;
let page;
process.on('exit', () => {
  backend.kill();
  browser?.process?.()?.kill();
  try { process.kill(-server.pid); } catch { /* already gone */ }
});
const need = (ok, message) => { if (!ok) throw new Error(message); };
const began = Date.now();
const say = (words) => console.log(`${((Date.now() - began) / 1000).toFixed(0).padStart(4)} s  ${words}`);
const drone = () => api('GET', '/check/drone');

async function check() {
  for (let i = 0; ; i++) { try { await api('GET', '/api/health'); break; } catch (e) { if (i > 80) throw e; await sleep(250); } }
  browser = await chromium.launch({ channel: 'chrome' });
  page = await browser.newPage({ viewport: { width: 1400, height: 1100 }, deviceScaleFactor: 2 });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  for (let i = 0; ; i++) { try { await page.goto(`http://localhost:${PAGE_PORT}`); break; } catch (e) { if (i > 40) throw e; await sleep(250); } }
  await page.getByText('Drone connected').waitFor({ timeout: 10000 });
  const type = async (words) => { await page.locator('#prompt').fill(words); await page.getByRole('button', { name: 'Send' }).click(); };
  const task = (more) => page.locator(`[data-testid=agent-mission]${more}`);
  const question = page.getByTestId('question');
  const ended = async (id) => {
    await task(`[data-id="${id}"]`).getByTestId('report').waitFor({ timeout: PLAN_MS });
    return task(`[data-id="${id}"]`).getAttribute('data-state');
  };

  // 1. Several of a thing: the drone asks which one, with numbered pictures.
  await type('I lost my red toy car. Can you find it?');
  await question.waitFor({ timeout: PLAN_MS });
  const options = page.getByTestId('option');
  await page.waitForFunction(() => [...document.querySelectorAll('[data-testid=option] img')].every((i) => i.complete));
  const widths = await options.locator('img').evaluateAll((all) => all.map((i) => i.naturalWidth));
  const asked = await question.innerText();
  need(widths.length === 3 && widths.every((w) => w > 0), `three numbered pictures were due, not ${widths.length}: ${asked}`);
  await page.screenshot({ path: '/tmp/phase16_question.png' });
  const second = await options.nth(1).innerText();
  say(`[1] asked "${asked.split('\n')[0]}" with ${widths.length} pictures; I pick ${second.replace(/\s+/g, ' ')}`);
  await options.nth(1).click();

  // 2. A new command in place of an answer is flown from where the drone is.
  await page.waitForFunction((old) => { const q = document.querySelector('[data-testid=question]'); return q && q.innerText !== old; }, asked, { timeout: 60000 });
  const [north, south] = [/(\d+) m north/, /(\d+) m south/].map((r) => Number(second.match(r)?.[1] ?? 0));
  const [east, west] = [/(\d+) m east/, /(\d+) m west/].map((r) => Number(second.match(r)?.[1] ?? 0));
  const there = await drone();
  need(there.flying && Math.hypot(there.position.north - (north - south), there.position.east - (east - west)) < 1.5,
    `the drone is not over the car I picked: ${JSON.stringify(there.position)}`);
  const flown = there.path.length;
  say('[2] it is over that car and asks whether to come back; I ask for something else instead');
  await type('Look for the blue ball instead and tell me how big it is');
  await task('[data-programs="2"]').waitFor({ timeout: PLAN_MS });
  await question.waitFor({ timeout: PLAN_MS });
  const after = await drone();
  need(!after.commands.length && after.flying && after.path.slice(flown).every(([, , up]) => up > 1), 'the drone came down before the new command');
  need(Math.hypot(after.position.north - 4, after.position.east - 20) < 1.5, `the drone is not over the ball: ${JSON.stringify(after.position)}`);
  say('[3] a second program flew it from there to the ball, without going home');

  // 3. Nobody answers: it comes home and reports.
  const before = Date.now();
  const id = await task('').getAttribute('data-id');
  need(await ended(id) === 'done', 'the mission did not end as done');
  need((await drone()).flying === false, 'nobody answered, and the drone did not land');
  say(`[4] nobody answered; it came home by itself, and the report was there after ${((Date.now() - before) / 1000).toFixed(0)} s`);
  await page.waitForFunction(() => [...document.querySelectorAll('[data-testid=evidence] img')].length > 0 && [...document.querySelectorAll('[data-testid=evidence] img')].every((i) => i.complete && i.naturalWidth));
  await page.screenshot({ path: '/tmp/phase16_report.png', fullPage: true });
  const report = await api('GET', `/api/agent/missions/${id}/report`);
  const record = readFileSync(join(missions, id, 'record.txt'), 'utf8');
  const numbers = (text) => (text.match(/\d+(\.\d+)?/g) ?? []);
  const words = report.text.split('\n')[0];
  const missing = numbers(words).filter((n) => !numbers(record).some((r) => Number(r).toFixed((n.split('.')[1] ?? '').length) === n));
  need(missing.length === 0, `the report has numbers that the record does not: ${missing}`);
  need((await page.getByTestId('report-text').innerText()).trim() === words, 'the page shows another report than the backend has');
  need(/1\.[0-9]/.test(words), `the report does not say how big the ball is: ${words}`);
  say(`[5] report: "${report.answer}: ${words}"; all ${numbers(words).length} numbers are in the record`);

  // 4. Something in the way leads to a new program.
  await api('POST', '/check/block');
  await type('Climb to 8 m and fly to 15 m north of the start');
  await task(`[data-id="${Number(id) + 1}"][data-programs="2"]`).waitFor({ timeout: PLAN_MS });
  const how = await ended(Number(id) + 1);
  say(`[6] blocked on the way; a second program ended the mission: ${(await page.getByTestId('report').innerText()).replace(/\n+/g, ' | ')}`);
  need(how === 'done', 'the mission did not go on after the obstacle');

  // 5. Stop, while the model is thinking.
  await type('Look for a yellow umbrella and photograph it');
  await task(`[data-id="${Number(id) + 2}"][data-state=planning]`).waitFor({ timeout: 10000 });
  await sleep(1500);
  const pressed = Date.now();
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  await task(`[data-id="${Number(id) + 2}"][data-state=stopped]`).waitFor({ timeout: 3000 });
  const took = Date.now() - pressed;
  need((await drone()).commands.at(-1) === 'HOLDING', 'Stop did not reach the drone');
  need(took < 1500, `Stop took ${took} ms`);
  say(`[7] Stop acted in ${took} ms while the model was thinking`);
  need(errors.length === 0, `errors in the page: ${errors.join('; ')}`);
}

const finish = async (code, words) => { console.log(words); await browser?.close().catch(() => {}); process.exit(code); };
setTimeout(() => finish(1, `FAIL: overall timeout (missions in ${missions}, log ${LOG})`), 540000).unref();
check().then(() => finish(0, 'PASS'), async (e) => {
  await page?.screenshot({ path: '/tmp/phase16_failed.png', fullPage: true }).catch(() => {});
  finish(1, `FAIL: ${e.message} (missions in ${missions}, log ${LOG}, page /tmp/phase16_failed.png)`);
});
