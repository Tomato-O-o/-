'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { filtered, duration, approvalRate } = require('./web/records.js');
const { steps } = require('./web/record-process.js');
const { range } = require('./web/compare.js');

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

const production = (item, record = {}) => steps(item, record, range, [['cut', '直切']]);

test('原件按编号归并，不计未采用的候选和规划镜头', () => {
  const source = { from: '素材库', name: '同名.mp4', type: '视频' };
  const sources = ['a', 'b', 'a'].map((assetId, i) =>
    ({ ...source, assetId, start: i, end: i + 1 }));
  const planning = {
    inputs: [{ name: '候选.mp4' }], plan: [{ source: 0, duration: 5 }],
    filtered: [{ source: 0, reason: '重复' }],
    events: [{ seconds: 0, title: '选镜', detail: '保留两份' }],
  };
  const result = production({ sources }, { planning });
  assert.deepEqual(result.map(step => step.label),
    ['素材', '选镜', '分镜', '剪辑', '声画', '导出', '初检']);
  assert.equal(result[0].value, '2 份');
  assert.match(result[0].rows[0].detail, /1、3/);
  assert.equal(result[1].rows[0].name, '0 秒 · 选镜');
  assert.equal(result[1].rows[1].detail, '重复');
  assert.equal(result[2].value, '1 镜');
  assert.equal(result[2].rows[0].shot, undefined);
  assert.equal(result[3].value, '3 镜');
});

test('按实际成片时间定位，保留原片区间、变速和转场，零秒可定位', () => {
  const sources = [
    { name: '片头', start: 0, end: 2, inPoint: 6, outPoint: 7, speed: 0.5 },
    { name: '片尾', start: 2, end: 4, anchor: 0 },
  ];
  const record = { export: [{ role: '开头' }, { transition: 'cut' }] };
  const { rows } = production({ sources }, record)[3];
  assert.deepEqual(rows.map(row => row.shot), [0, 1]);
  assert.match(rows[0].name, /0–2 秒 · 开头/);
  assert.match(rows[0].detail, /原片 6–7 秒 · 0.5×/);
  assert.match(rows[1].detail, /参考点约 0 秒 · 直切/);
});

test('无效时段不提供定位，导出镜数不一致时不借用其他分镜的说明', () => {
  const sources = [{ start: -1, end: 3 }, { start: 4, end: 4 }, { start: null, end: 1 }];
  const { rows } = production({ sources }, { export: [{ role: '错位' }] })[3];
  assert.ok(rows.every(row => row.shot === undefined && !row.name.includes('错位')));
});

test('旧片区分没有记录、无配音和已做初检，不能以有文件推断制作过程', () => {
  const unknown = production(old.item);
  assert.deepEqual(unknown.map(step => Boolean(step.value)),
    [false, false, false, false, false, true, false]);
  const record = { voiced: false, interpolated: [2], export: [{ text: 'A' }] };
  const partial = production(mixed.item, record);
  assert.equal(partial[0].value, '2 组');
  assert.equal(partial[4].value, '无配音');
  assert.deepEqual(partial[4].rows.map(row => row.detail), ['无配音', '第 2 镜', 'A']);
  assert.equal(partial[6].value, '');
});

test('导出区分影片时长、渲染耗时和执行记录，缺少时长不推算', () => {
  const record = {
    actualSeconds: 15, renderSeconds: 48.2, ratio: '3:4',
    timeline: [{ title: '核对成片时长', seconds: 42 }],
  };
  const step = production(old.item, record)[5];
  assert.equal(step.value, '15 秒');
  assert.equal(step.rows[1].detail, '48.2 秒');
  assert.equal(step.rows[2].name, '42 秒 · 核对成片时长');
  assert.equal(production(old.item)[5].value, '有文件');
});

test('本机初检和平台回执分别显示，保留驳回原因和零占比', () => {
  const quality = { status: '本机初检通过', inspection: { share: 0, overlap: 0 } };
  const platform = { state: '驳回', reason: '请检查画面' };
  const check = production({ quality, platform })[6];
  assert.equal(check.value, '通过');
  assert.equal(check.issue, true);
  assert.match(check.rows[0].detail, /占比 0%/);
  assert.match(check.rows.at(-1).detail, /驳回 · 请检查画面/);
  const blocked = production({ quality: { blockers: ['原片不足'], warnings: ['需复核'] } })[6];
  assert.equal(blocked.value, '未通过');
  assert.deepEqual(blocked.rows.map(row => row.detail), ['原片不足', '需复核']);
});
