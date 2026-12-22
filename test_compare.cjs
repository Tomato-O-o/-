'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const compare = require('./web/compare.js');
const a = 'a'.repeat(64);
const b = 'b'.repeat(64);
const src = { from: '素材库', type: '视频', name: '商品.mp4', assetId: a,
  start: 1, end: 3, inPoint: 9.165, outPoint: 11.165, speed: 1 };
const upload = { from: '上传', type: '图片', start: 0, end: 1, name: '图1.png', assetId: b };
const shots = [upload, src, { ...src, start: 3, end: 4 }, { ...src, start: 4, end: 7, assetId: b }];

test('group by actual library ID, exclude uploads even if the ID is present', () => {
  const files = compare.groups(shots);
  assert.deepEqual(files.map(f => [f.key, f.shots, f.duration]), [[a, [1, 2], 3], [b, [3], 3]]);
  assert.deepEqual(compare.groups([upload, { ...src, from: '生成' }]), []);
  assert.equal(compare.resolve(upload, []).id, undefined);
});
test('use the next shot at an exact cut and hold the last at end', () => {
  assert.deepEqual([0, .999, 1, 2.999, 3, 7].map(time => compare.indexAt(shots, time)), [0, 0, 1, 1, 2, 3]);
  assert.equal(compare.indexAt([], 0), -1);
});
test('mirror source time and slow motion within the recorded range', () => {
  assert.equal(compare.position(src, 1).time, 9.165);
  assert.equal(compare.position(src, 1.5).time, 9.665);
  assert.equal(compare.position({ ...src, speed: .5 }, 2).time, 9.665);
  const last = compare.position({ ...src, outPoint: 10 }, 2.9);
  assert.equal(last.hold, true);
  assert.ok(last.time < 10);
});
test('old anchors never imply known in and out points', () => {
  assert.equal(compare.position({ ...src, inPoint: null, anchor: 0 }, 2), null);
  assert.equal(compare.position({ ...src, outPoint: 2 }, 2), null);
  assert.equal(compare.range({ anchor: 0 }), '参考点约 0 秒');
});
test('only offer a unique same-name candidate, never silently substitute new files', () => {
  const old = { ...src, assetId: undefined };
  const row = { name: old.name, video: true, id: b };
  assert.deepEqual(compare.resolve(old, [row]), { id: b, candidate: true });
  for (const catalog of [[], [row, { ...row, id: a }], [{ ...row, archived: true }], [{ ...row, video: false }]]) {
    assert.equal(compare.resolve(old, catalog).id, undefined);
  }
  assert.deepEqual(compare.resolve(src, [row]), { id: a });
  assert.equal(compare.resolve({ ...src, assetId: 'invalid' }, [row]).id, undefined);
});
test('still image sources never receive video time ranges', () => {
  const image = { ...upload, from: '素材库' };
  assert.equal(compare.range(image), '静态图片');
  assert.equal(compare.groups([image])[0].duration, 1);
});
