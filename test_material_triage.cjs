'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { classify, currentProgress, recentWindow, splitClips } = require('./web/material-triage.js');

const item = {
  video: true, state: '待复核', canonical_source: '双视觉模型',
  canonical_product: '面条', labels: ['面条'], process: { indexState: 'ready' },
};

test('排队与处理中不能误算缺品名，已失败和未知单列', () => {
  const withPhase = indexState => classify({ ...item, state: '缺品名', process: { indexState } });
  assert.equal(withPhase('queued').status, '排队中');
  assert.equal(withPhase('processing').group, '等待识别');
  assert.equal(withPhase('failed').status, '识别失败');
  assert.equal(withPhase(null).status, '状态待核');
  assert.equal(withPhase('ready').group, '需人工看');
});

test('AI 品名与同款分开，单模型、文件名、冲突及待重审均保留人工入口', () => {
  assert.equal(classify(item).group, 'AI 已识别');
  assert.equal(classify({ ...item, canonical_source: 'OCR' }).group, 'AI 已识别');
  const conflict = classify({ ...item, productMatch: { tier: '冲突排除', reason: '规格不符' } });
  assert.equal(conflict.status, '商品冲突');
  assert.equal(conflict.reason, '规格不符');
  for (const extra of [
    { canonical_source: '仅单模型推测' }, { canonical_source: '文件名线索' },
    { productMatch: { tier: '冲突排除' } }, { labels: [] }, { state: '需重审' },
    { state: '编号冲突' }, { state: '原件异常' }, { state: '仅相关' },
  ]) {
    assert.equal(classify({ ...item, ...extra }).group, '需人工看');
  }
  assert.equal(item.state, '待复核');
  assert.equal(item.bound, undefined);
});

test('保留有效人工决定，AI 暂缓有单独的待补证入口', () => {
  const held = { ...item, state: '暂缓' };
  assert.equal(classify(held).group, '已处理');
  const last = { actorType: 'AI', evidence: { verdict: '待补证' } };
  assert.equal(classify({ ...held, last }).group, '需人工看');
  const bound = classify({ ...item, last, state: '人工绑定', bound: '12345678' });
  assert.equal(bound.status, 'AI 复核绑定');
  assert.equal(bound.group, '已处理');
});

test('有口播或画面文字的素材可单查，不暗示已确认商品，未读到状态时不猜测', () => {
  const missing = { ...item, state: '缺品名' };
  const review = hasText => classify({ ...missing, process: { indexState: 'ready', hasText } });
  assert.equal(review(true).group, '需人工看');
  assert.equal(review(true).status, '有文字待核品名');
  assert.equal(review(false).status, '看画面核品名');
  assert.equal(review(null).status, '缺品名');
});

test('进度更新不得回退人工决定或覆盖其它原片', () => {
  const old = { id: 'a', last: { seq: 2 } };
  assert.equal(currentProgress(old, { id: 'a' }), false);
  assert.equal(currentProgress(old, { id: 'a', last: { seq: 1 } }), false);
  assert.equal(currentProgress(old, { id: 'b', last: { seq: 3 } }), false);
  assert.equal(currentProgress(old, old), true);
  assert.equal(currentProgress(old, { id: 'a', last: { seq: 3 } }), true);
});

test('分镜不以动作猜主物体，跳过坏时间，保留人工线索和零秒', () => {
  const result = splitClips([
    { start: 0, end: 2, objects: [], actions: ['翻炒'] },
    { start: 2, end: 3, objects: ['包装'], checked: true },
    { start: 3, end: 4, objects: ['锅'], uncertain: true },
    { start: -1, end: 3 }, { start: 2, end: 2 }, { start: null, end: 1 },
  ]);
  assert.deepEqual(result.待看.map(row => row.start), [0, 3]);
  assert.match(result.待看[0].text, /翻炒/);
  assert.match(result.有标签[0].text, /已核对/);
});

test('最近入库按连续时间显示，保留半小时边界，不把更早和无时间记录并入', () => {
  const entries = [77, 47, 46, 15, 0].map(t => ({ process: { addedAt: t * 60000 } }));
  assert.deepEqual(recentWindow(entries), entries.slice(0, 3));
  assert.deepEqual(recentWindow([{}]), []);
  assert.deepEqual(recentWindow([]), []);
});
