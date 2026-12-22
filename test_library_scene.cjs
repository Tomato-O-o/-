'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  matchesSceneWords, needsProductReview, sceneSummary, evidenceMatches, sceneSource,
} = require('./web/library.js');

test('同段合并后按标签区分来源，不能把本机覆盖范围当作远程核验', () => {
  const row = {
    objects: ['黄油', '锅'], actions: ['倒入'], observed: ['黄油', '倒入'],
    support: { 锅: 3 }, astra: true, multi: true,
  };
  assert.equal(sceneSource(row), 'Astra 与本机');
  assert.deepEqual(sceneSummary(row), ['画面 · 黄油', '工具 · 锅', '动作 · 倒入']);
  assert.equal(matchesSceneWords(row, '黄油 锅'), true);
  assert.equal(evidenceMatches(row, 'astra', '黄油', '倒入'), true);
  assert.equal(evidenceMatches(row, 'multi', '锅', ''), true);
  assert.equal(evidenceMatches(row, 'multi', '锅', '倒入'), false);
  assert.equal(evidenceMatches(row, 'astra', '锅 黄油', ''), false);
  assert.equal(evidenceMatches(row, 'checked', '黄油', ''), false);
});

test('只对宽泛名称扩展检索，不反推包装形式或确切品种', () => {
  const row = { objects: ['包装袋', '半颗鸡蛋'], actions: ['打发'] };
  assert.equal(matchesSceneWords(row, '包装 鸡蛋 搅拌'), true);
  assert.equal(matchesSceneWords(row, '包装盒'), false);
  assert.equal(matchesSceneWords({ objects: ['包装'], actions: [] }, '包装袋'), false);
  assert.equal(matchesSceneWords({ objects: ['蛋挞', '皮蛋'], actions: [] }, '鸡蛋'), false);
});

test('核验后仍缺商品排除已补正、未核验和发送中的素材', () => {
  const item = { category: '待确认', productTags: [], astra: { state: 'unknown' } };
  assert.equal(needsProductReview(item), true);
  assert.equal(needsProductReview({ ...item, astra: { state: 'uncertain' } }), true);
  assert.equal(needsProductReview({ ...item, category: '陈皮瓜子', productTags: ['陈皮瓜子'] }), false);
  assert.equal(needsProductReview({ ...item, astra: { state: 'sending' } }), false);
  assert.equal(needsProductReview({ ...item, astra: undefined }), false);
});

test('按同段的物体与动作联合搜索，不能跨段补齐条件', () => {
  const rows = [
    { objects: ['炒锅', '五花肉'], actions: ['锅中翻炒'] },
    { objects: ['玻璃碗', '鸡蛋'], actions: ['搅拌'] },
  ];
  assert.equal(matchesSceneWords(rows[0], '锅 肉、翻炒'), true);
  assert.equal(matchesSceneWords(rows[1], '鸡蛋，碗'), true);
  assert.equal(rows.some(row => matchesSceneWords(row, '鸡蛋 锅')), false);
  assert.equal(matchesSceneWords(rows[0], ''), true);
  assert.equal(matchesSceneWords(rows[0], '牛肉'), false);
});

test('相似字样不充当目标物体，不把果肉当肉或锅铲当锅', () => {
  const row = { objects: ['果肉', '锅铲', '刀豆', '皮蛋'], actions: ['手持展示'] };
  for (const query of ['肉', '锅', '刀', '鸡蛋', 'constructor']) {
    assert.equal(matchesSceneWords(row, query), false);
  }
  assert.equal(matchesSceneWords(row, '皮蛋 展示'), true);
});
