'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { filtered, duration, approvalRate } = require('./web/records.js');

test('光合目标严格超过 95%，不使用显示百分比判断', () => {
  const sample = (passed, rejected) => [
    ...Array(passed).fill({ state: '通过' }),
    ...Array(rejected).fill({ state: '驳回' }),
  ];
  const exact = approvalRate(sample(95, 5), 'state');
  assert.equal(exact.above, false);
  assert.equal(exact.needed, 1);
  assert.equal(approvalRate(sample(96, 4), 'state').above, true);
  assert.equal(approvalRate(sample(28, 2), 'state').needed, 11);
  assert.equal(approvalRate(sample(29, 1), 'state').above, true);
  assert.equal(approvalRate(sample(19001, 1000), 'state').above, true);
  assert.equal(approvalRate(sample(18999, 1000), 'state').above, false);
});

test('本机质检、待审和无数据不产生光合通过率，返工通过保留首审驳回', () => {
  const rows = [{ state: '审核中' }, { state: '未送审' }, { state: '本机初检通过' }, null];
  assert.equal(approvalRate(rows, 'state').above, null);
  rows.push({ state: '通过', firstDecision: '驳回' });
  assert.equal(approvalRate(rows, 'state').rate, '100.00');
  assert.equal(approvalRate(rows, 'firstDecision').rate, '0.00');
});

const old = { item: { file: '成片-20261216-150315-old.mp4' } };
const mixed = {
  item: {
    file: '成片-20261217-145818-mixed.mp4',
    title: '早餐细面',
    sources: [
      { from: '上传', name: '图1.png' },
      { from: '素材库', name: '3 (188).mp4' },
      { from: '素材库', name: '3 (188).mp4' },
    ],
  },
};
const planned = { sample: { goal: '实拍示范' } };

test('按原片文件名匹配，多镜使用只返回一条，混剪同时属于两种来源', () => {
  assert.deepEqual(filtered([old, mixed], ' 3 (188).MP4 ', '素材库'), [mixed]);
  assert.deepEqual(filtered([old, mixed], '早餐', '上传'), [mixed]);
  assert.deepEqual(filtered([old, mixed], '', '生成'), []);
  assert.deepEqual(filtered([old, mixed], '2026-12-17 14:58', ''), [mixed]);
});

test('升降序不修改原列表，兼容没有逐镜信息的旧成片', () => {
  const list = [old, mixed];
  assert.deepEqual(filtered(list, ' ', ''), [mixed, old]);
  assert.deepEqual(filtered(list, '', '', true), [old, mixed]);
  assert.deepEqual(list, [old, mixed]);
  assert.deepEqual(filtered(list, 'old.mp4', ''), [old]);
  assert.deepEqual(filtered([], '', ''), []);
});

test('未生成的示范可以搜索，不假定它已使用素材库', () => {
  assert.deepEqual(filtered([planned], '实拍', ''), [planned]);
  assert.deepEqual(filtered([planned], '', '素材库'), []);
});

test('显示整秒时长，区分零时长和不可用时长', () => {
  assert.equal(duration(0), '0:00');
  assert.equal(duration(59.99), '1:00');
  assert.equal(duration(61), '1:01');
  for (const n of [null, undefined, NaN, Infinity, -1]) {
    assert.equal(duration(n), '');
  }
});

test('可以按通用动作快速找到实际使用该动作的版本', () => {
  const version = { item: { file: '剪辑.mp4', sources: [
    { from: '素材库', name: '2.mp4', commonAction: '打蛋', identity: '通用片段 · 打蛋' },
  ] } };
  assert.deepEqual(filtered([old, mixed, version], '打蛋', ''), [version]);
  assert.deepEqual(filtered([version], '通用片段', '素材库'), [version]);
});

test('按未入镜的原素材名查找成片，不把它计作实际使用的来源', () => {
  const example = { item: { file: 'sample.mp4', originals: [{ name: '试拍片段.mov', from: '上传' }],
    sources: [{ name: '主片.mp4', from: '素材库' }] } };
  assert.deepEqual(filtered([example, mixed], '试拍片段.MOV', ''), [example]);
  assert.deepEqual(filtered([example], '试拍片段', '上传'), []);
});
