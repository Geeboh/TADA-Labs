// Optional. Set NODE_PATH for playwright-core and CHROMIUM_PATH for a local Chromium if needed.
// From FRA-01, run node tests/discovery-browser.mjs after building the library.
import assert from 'node:assert/strict';
import {readdir} from 'node:fs/promises';
import {createRequire} from 'node:module';

const {chromium} = createRequire(import.meta.url)('playwright-core');
const base = new URL('../discoveries/', import.meta.url);
const files = (await readdir(base)).filter(name => name.endsWith('.html')).sort();
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH || undefined});
try {
  const page = await browser.newPage({serviceWorkers: 'block'});
  page.setDefaultTimeout(4000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('requestfailed', request => errors.push(request.url()));
  await page.route('**/*', route => route.request().url().startsWith(base.href)
    ? route.continue() : route.abort());
  const click = id => page.click('#' + id);
  const read = id => page.textContent('#' + id);
  const check = async (id, expected) => assert.match(await read(id), expected, id);
  const select = (id, value) => page.selectOption('#' + id, value);
  const tests = {
    async index() {
      const cards = page.locator('.card:visible');
      assert.equal(await cards.count(), files.length - 2);
      await page.fill('#search', 'half a byte');
      assert.ok(await cards.count() > 0 && await cards.count() < files.length - 2);
      await page.fill('#search', 'zzzz-no-such-discovery');
      assert.equal(await cards.count(), 0);
      await check('library-count', /\b0\b/);
      await page.fill('#search', '');
      await select('outcome', {index: 1});
      assert.ok(await cards.count() > 0 && await cards.count() < files.length - 2);
      await select('outcome', {index: 0});
      assert.equal(await cards.count(), files.length - 2);
    },
    async research() {
      const rows=page.locator('#entries details:visible');
      assert.equal(await rows.count(), 74);
      await page.click('a[href="#tested"]');
      await page.waitForFunction(()=>document.querySelectorAll('#entries details:not([hidden])').length===57);
      await select('level','Pilot'); assert.equal(await rows.count(),49);
      await click('clear');
      await page.click('a[href="#underway"]');
      await page.getByText(/No experiments were listed/).waitFor();
      await page.click('a[href="#todo"]');
      await page.waitForFunction(()=>document.querySelectorAll('#entries details:not([hidden])').length===17);
      await select('project','LAB-F01');assert.equal(await rows.count(),13);
      await page.fill('#query','F01-X');assert.equal(await rows.count(),1);
      await page.click('#F01-X summary');await page.click('#F01-X a[href="#F01-X"]');
      await page.waitForURL('**/research.html#F01-X');
      assert.ok(await page.isVisible('#F01-X a[href="old-reader.html"]'));
      await click('clear');
    },
    async swaps() {
      await check('total', /^5,384$/); await check('worse', /^7$/); await check('certain', /^32$/);
      await click('begin'); await check('total', /^7,352$/); await check('certain', /^96$/);
      await click('first'); assert.ok(Number(await read('worse')) > 0);
    },
    async invariance() {
      await check('survive', /^12 of 197 /);
      await click('strict'); await check('survive', /^1 of 197 /);
      await page.press('#program', 'End'); await check('pid', /^240$/);
    },
    async aliases() {
      await check('after', /^0 changed/);
      await select('trial', '2'); await check('after', /^27 changed/);
    },
    async 'hidden-cell'() {
      await check('after', /^7 unchanged/);
      await click('contrast'); await check('after', /^0 unchanged/);
    },
    async residual() {
      await check('difference', /^32,131 B$/);
      await click('install'); await check('difference', /^40,426 B$/);
      await click('flip'); await check('difference', /^6,705 B$/); await check('verdict', /saves/);
      await click('install'); await check('difference', /^1,590 B$/); await check('verdict', /adds/);
    },
    async 'old-reader'() {
      await check('gap', /6[.]996 ms/);
      await click('whatif'); await check('gap', /0[.]680 ms/); await check('threshold', /856 reads/);
      await click('revert'); await check('gap', /6[.]996 ms/);
    },
    async 'half-byte'() {
      assert.equal(await page.inputValue('#k'), '4');
      await check('npath', /^240$/);
      await click('demo'); await check('verdict', /^Unknown$/);
      await click('contrast'); await check('verdict', /^Yes$/);
      const before = await read('actual');
      await page.locator('#picked button').first().click();
      assert.notEqual(await read('actual'), before);
    },
    async 'two-observations'() {
      await check('matches', /^1$/);
      await click('sample'); await check('matches', /^2$/);
      await click('sample'); await page.press('#position', 'End'); await check('matches', /^1$/);
    },
    async 'repair-equations'() {
      await check('repair', /Exact repair/);
      await click('simplify'); await check('repair', /Wrong repair/);
      await page.press('#trial', 'Home'); await check('repair', /Correct by chance/);
    },
    async 'repair-index'() {
      await select('damage', 'row'); await check('resolution', /64 of 64/);
      await select('damage', 'corners'); await click('swap');
      await check('calculation', /^0 of 128/); await check('resolution', /Different tile/);
    },
    async 'pair-order'() {
      await click('tie'); await check('verdict', /Unknown/);
      await click('next'); await check('verdict', /Yes/); await check('ranked', /65,536/);
    },
    async mountain() {
      await click('below'); await check('connection', /Separate/);
      await click('restore'); await check('connection', /Connected/);
      await select('column', 'unknown'); await check('connection', /Unknown/);
    },
    async offset() {
      await click('split'); await check('seam', /^220$/);
      await click('rejoin'); await check('seam', /^-7$/);
    },
    async 'integer-cost'() {
      await click('tiny'); await check('direction', /Extra/);
      await click('restore'); await check('packed', /^293 B$/);
    },
    async stride() {
      await click('loss'); await check('change', /^-166$/);
      await click('gain'); await check('change', /^\+/);
    },
    async purpose() {
      await click('win'); await check('effect', /saved/);
      await click('charge'); await check('effect', /Extra/);
      await page.press('#bits', 'End'); await check('unknown', /^0$/);
    },
  };
  for (const id of Object.keys(tests)) assert.ok(files.includes(id + '.html'), id);
  for (const width of [360, 1050]) {
    await page.setViewportSize({width, height: 820});
    for (const file of files) {
      const id = file.slice(0, -5);
      console.log(width, id);
      await page.goto(new URL(file, base).href);
      if (!['index','research','half-byte'].includes(id)) {
        assert.ok(await page.isVisible('#play'));
        assert.ok(await page.locator('#play :is(button,input,select)').count());
      }
      const fits = async () => assert.ok(await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth), 'horizontal overflow in ' + file);
      await fits();
      await tests[id]?.();
      await page.locator('details').evaluateAll(nodes=>nodes.forEach(n=>n.open=true));
      await fits();
      assert.deepEqual(errors, []);
    }
  }
  console.log('Offline browser checks passed for', files.length, 'pages at both widths.');
} finally {
  await browser.close();
}
