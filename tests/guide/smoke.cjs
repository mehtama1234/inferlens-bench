// Playwright smoke test for the /guide/ pages.
// Run: node tests/guide/smoke.cjs   (needs `pip install -e .` and Node `playwright` with Chromium)
// Starts the gateway on a free port, then checks each page at 1440 and 390 px for console
// errors and horizontal scroll, and walks the four data states (loading, error+retry, empty, populated).
const { spawn } = require('child_process');
const net = require('net');
const { chromium } = require('playwright');

function freePort() {
  return new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
}
async function waitUp(url, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) { try { const r = await fetch(url); if (r.ok) return; } catch (e) { /* not yet */ } await new Promise((r) => setTimeout(r, 150)); }
  throw new Error('gateway did not start');
}
const fails = [];
function check(ok, msg) { console.log((ok ? 'ok   ' : 'FAIL ') + msg); if (!ok) fails.push(msg); }

(async () => {
  const port = await freePort();
  const base = 'http://127.0.0.1:' + port;
  const srv = spawn('python', ['-m', 'uvicorn', '--factory', 'inferlens_bench.gateway:create_gateway_app', '--port', String(port), '--log-level', 'warning'], { stdio: 'inherit' });
  let browser;
  try {
    await waitUp(base + '/health', 20000);
    browser = await chromium.launch();
    for (const w of [1440, 390]) {
      for (const path of ['/guide/', '/guide/kv', '/guide/evidence']) {
        const page = await browser.newPage({ viewport: { width: w, height: 900 } });
        const errs = [];
        page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); });
        page.on('pageerror', (e) => errs.push(String(e)));
        await page.goto(base + path);
        await page.waitForSelector('html[data-ready]');
        if (path === '/guide/') await page.waitForSelector('#backends-body[data-state=populated]');
        if (path === '/guide/evidence') await page.waitForSelector('#ev-body[data-state=populated], #ev-body[data-state=empty]');
        if (path === '/guide/kv') { await page.click('#kvform button[type=submit]'); await page.waitForSelector('#kv-body[data-state=populated]'); }
        const sx = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        check(errs.length === 0, `${path} @${w}: 0 console errors ${errs.join(' | ')}`);
        check(sx <= 0, `${path} @${w}: no horizontal scroll (${sx}px)`);
        await page.close();
      }
    }
    // Four states on the backends view.
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errs = [];
    page.on('pageerror', (e) => errs.push(String(e)));
    let release;
    const gate = new Promise((r) => { release = r; });
    await page.route('**/v1/backends', async (r) => { await gate; await r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' }); });
    await page.goto(base + '/guide/');
    await page.waitForSelector('#backends-body[data-state=loading] .skel');
    check(true, 'state: loading');
    release();
    await page.waitForSelector('#backends-body[data-state=error] [data-retry]');
    check(true, 'state: error with Retry');
    await page.unroute('**/v1/backends');
    await page.route('**/v1/backends', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: '{"backends":[]}' }));
    await page.click('#backends-body [data-retry]');
    await page.waitForSelector('#backends-body[data-state=empty]');
    check(true, 'state: empty after retry');
    await page.unroute('**/v1/backends');
    await page.click('#refresh');
    await page.waitForSelector('#backends-body[data-state=populated] table');
    check(true, 'state: populated');
    // Form validation: an invalid value sends nothing.
    await page.goto(base + '/guide/kv');
    await page.fill('#batch_size', '0');
    let posted = false;
    page.on('request', (rq) => { if (rq.url().endsWith('/v1/kv-plan')) posted = true; });
    await page.click('#kvform button[type=submit]');
    check(!posted && /nothing sent/.test(await page.textContent('#kv-status')), 'kv: invalid input sends nothing');
    check(errs.length === 0, 'state walk: 0 page errors');
  } catch (e) {
    fails.push(String(e)); console.error(e);
  } finally {
    if (browser) await browser.close();
    srv.kill();
  }
  console.log(fails.length ? `\n${fails.length} failure(s)` : '\nall smoke checks passed');
  process.exit(fails.length ? 1 : 0);
})();
