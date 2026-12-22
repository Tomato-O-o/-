'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const intake = require('./web/intake.js');

test('多选自动分批，单文件过大或空文件不影响其余素材', () => {
  const files = Array.from({ length: 26 }, (_, i) => ({ name: '素材' + i + '.mp4', size: 1 }));
  const full = { name: 'full.MOV', size: 1024 ** 3 };
  const result = intake.batches([...files, full, { name: 'bad', size: 0 }, { name: 'large', size: full.size + 1 }]);
  assert.deepEqual(result.chunks.map(rows => rows.length), [12, 12, 2, 1]);
  assert.equal(result.errors.length, 2);
  assert.deepEqual(result.chunks.flat(), [...files, full]);
});

test('混合文件保留视频并报告不支持的图片', () => {
  const video = { name: 'a.webm', size: 20 };
  const result = intake.batches([{ name: 'a.jpg', size: 10 }, video]);
  assert.deepEqual(result.chunks, [[video]]);
  assert.match(result.errors[0], /a.jpg.*仅支持/);
});

test('选入未使用不计引用，移出后不轮询', () => {
  assert.equal(intake.used([{ shots: 0 }, { shots: 3 }, { shots: 1 }]), 2);
  assert.equal(intake.pending({ indexState: 'processing', archived: true }), false);
  assert.equal(intake.pending({ indexState: 'queued' }), true);
  assert.equal(intake.pending({ indexState: 'failed' }), false);
});


test('长时间索引跨多轮继续刷新，离开页面丢弃旧响应，完成后停止', async context => {
  context.mock.timers.enable({ apis: ['setTimeout'] });
  const rows = [{ id: 'a', indexState: 'queued' }];
  const list = { querySelector: () => null };
  const updates = [];
  let calls = 0;
  let active = true;
  const load = async () => {
    calls += 1;
    return [{ id: 'a', indexState: calls < 3 ? 'processing' : 'ready' }];
  };
  const watch = intake.watch(list, () => rows, () => updates.push(rows[0].indexState), {}, () => active, load);
  watch.schedule();
  context.mock.timers.tick(1800);
  active = false;
  watch.stop();
  await Promise.resolve();
  assert.deepEqual(updates, []);
  active = true;
  watch.schedule();
  for (let i = 0; i < 4; i += 1) {
    context.mock.timers.tick(1800);
    await Promise.resolve();
  }
  assert.deepEqual(updates, ['processing', 'ready']);
  assert.equal(calls, 3);
});

