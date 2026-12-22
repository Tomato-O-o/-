'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');
const { ensureService, diagnostic, failureCode } = require('./startup.cjs');

function harness(probe, onStart) {
  let time = 0;
  const log = [];
  const children = [];
  const run = () => ensureService({
    record: line => log.push(line),
    probe: () => probe(time, children),
    wait: ms => { time += ms; },
    now: () => time,
    launch: () => {
      const child = Object.assign(new EventEmitter(), {
        stderr: new PassThrough(), pid: children.length + 123, unref: () => undefined,
      });
      children.push(child);
      queueMicrotask(() => onStart?.(child, children.length));
      return child;
    },
  });
  return { children, log, run };
}

test('restarts only after a confirmed child exit and accepts the verified new owner', async () => {
  const t = harness((time, children) => children.length === 2 ? 'owned' : 'offline', (child, n) => {
    if (n === 1) {
      child.emit('close', 1);
    }
  });
  await t.run();
  assert.equal(t.children.length, 2);
  assert.match(t.log.at(-1), /ready/);
});

test('slow startup never produces two workers', async () => {
  const slow = harness(time => time >= 26000 ? 'owned' : 'offline');
  await slow.run();
  assert.equal(slow.children.length, 1);
  const stuck = harness(() => 'offline');
  await assert.rejects(stuck.run(), /超时/);
  assert.equal(stuck.children.length, 1);
});

test('waits for upgrade handoff, refuses to claim a different desktop service', async () => {
  const t = harness((time, children) => time < 3000 ? 'other' : (children.length ? 'owned' : 'offline'));
  await t.run();
  assert.equal(t.children.length, 1);
  const blocked = harness(() => 'other');
  await assert.rejects(blocked.run(), /归属/);
  assert.equal(blocked.children.length, 0);
});

test('bounded retries classify missing interpreter and sanitize failure messages', async () => {
  const t = harness(() => 'offline', child => {
    child.pid = undefined;
    child.emit('error', Object.assign(new Error('private'), { code: 'ENOENT' }));
    child.emit('close', -2);
  });
  await assert.rejects(t.run(), /Python/);
  assert.equal(t.children.length, 3);
  assert.doesNotMatch(t.log.join(''), /private/);
  assert.equal(failureCode({ code: 'invalid/path' }), 'unknown');
});

test('keeps safe diagnostics without saving stderr or account data', async () => {
  const t = harness(() => 'offline', child => {
    child.stderr.write("private\nModuleNotFoundError: No module named 'fetch_siglip'");
    child.emit('close', 1);
  });
  await assert.rejects(t.run(), /缺少模块 fetch_siglip/);
  assert.equal(t.children.length, 3);
  assert.doesNotMatch(t.log.join(''), /private/);
  assert.equal(diagnostic('OSError: [WinError 10048]'), 'port-unavailable');
  assert.equal(diagnostic('RuntimeError: 剪序服务仍在运行'), 'service-lock');
});
