'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { setImmediate: flush } = require('node:timers/promises');
const { startMonitor, needsCheck } = require('./audit-monitor.cjs');

const movie = '4'.repeat(32);
const file = '成片-20261221-100000-' + movie + '.mp4';
const pending = { file, platform: { state: '审核中', revision: 1, listing: { videoId: '8000000000000001' } } };
const fresh = { file, platform: { state: '未送审', revision: 0 } };

test('only pending works and recent unbound verified uploads trigger a platform read', () => {
  const now = Date.now();
  const proof = { movie, verified: now - 1000 };
  assert.ok(needsCheck([pending], [], now));
  assert.ok(needsCheck([fresh], [proof], now));
  assert.ok(!needsCheck([fresh], [], now));
  for (const verified of [now + 1, now - 3600001, null, undefined]) {
    assert.ok(!needsCheck([fresh], [{ movie, verified }], now));
  }
  for (const state of ['通过', '驳回', '未送审']) {
    assert.ok(!needsCheck([{ file, platform: { ...pending.platform, state } }], [proof], now));
  }
  assert.ok(!needsCheck([{ file, platform: { state: '审核中', listing: { videoId: 'invalid' } } }], [], now));
});

test('fresh lookup continues after an unchanged pending page and stops on decision', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const records = [structuredClone(pending)];
  let reads = 0;
  const stop = startMonitor({ report: assert.fail }, async () => needsCheck(records, [], Date.now()), async () => {
    reads += 1;
    if (reads === 2) {
      records[0].platform.state = '通过';
    }
    return true;
  });
  await flush();
  assert.equal(reads, 1);
  t.mock.timers.tick(59999);
  await flush();
  assert.equal(reads, 1);
  t.mock.timers.tick(1);
  await flush();
  assert.equal(reads, 2);
  t.mock.timers.tick(60000);
  await flush();
  assert.equal(reads, 2);
  stop();
});

test('delayed monitor backs off then pauses after three failures, without parallel rounds', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const messages = [];
  let calls = 0;
  const stop = startMonitor({ report: text => messages.push(text), delayFirst: true },
    async () => true, async () => { calls += 1; return false; });
  assert.equal(calls, 0);
  for (const delay of [60000, 120000, 240000, 600000]) {
    t.mock.timers.tick(delay);
    await flush();
  }
  assert.equal(calls, 3);
  assert.ok(stop.paused());
  assert.match(messages.at(-1), /暂停/);
  stop();
});

test('closing while a local check is still running cancels platform access', async () => {
  let calls = 0;
  const stop = startMonitor({ report: assert.fail }, async () => true, async () => { calls += 1; });
  stop();
  await flush();
  assert.equal(calls, 0);
});
