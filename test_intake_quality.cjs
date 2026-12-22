'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { intakeSummary } = require('./web/library.js');

test('入库质检展示商品线索、画质与证据边界', () => {
  const intake = {
    frames: { count: 4, soft: 0, similar: 0 },
    stage: '需补高清',
    otherZoom: 1.8,
    otherAdjacent: 0,
    issues: ['补拍高清'],
    proof: {
      role: '配料应用',
      via: ['字幕'],
      view: '小方外层',
      limit: '成品就是所售商品',
      retake: '裹料过程',
      sensitive: ['零添加'],
    },
  };
  const item = { video: true, usage: '单独登记', suitability: { intake } };
  const text = intakeSummary(item).join(' ');
  for (const term of ['需补高清', '0 张', '0 对', '1.8', '配料应用', '小方外层', '零添加', '裹料过程']) {
    assert.ok(text.includes(term));
  }
  assert.deepEqual(intakeSummary({ ...item, archived: true }), []);
  assert.deepEqual(intakeSummary({ ...item, usage: '' }), []);
  assert.deepEqual(intakeSummary({ ...item, suitability: {} }), []);
});
