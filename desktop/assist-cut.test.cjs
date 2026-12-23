'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const { select, cut, inventory, subject, trialSources, visible, canPreview, restoreRows,
  receiptMatches, evidenceText, follow } = require('../web/assist-cut.js');

const itemId = '1107300200225';
const product = { itemId, name: '正宗锦大手工花生牛轧糖500g' };
const base = { id: 'c'.repeat(64), name: '原片.mp4', usage: '导入授权', video: true,
  ids: [], process: { indexState: 'ready' }, category: '牛轧糖', labels: ['牛轧糖'], choices: [{ id: itemId }] };
const exact = { ...base, bound: itemId };
const cache = () => {
  const map = new Map();
  return { getItem: name => map.get(name), setItem: (name, key) => map.set(name, key), removeItem: name => map.delete(name) };
};

test('fallback selects corroborated originals, excluding weak, unrelated or held footage', () => {
  const row = { ...base, selectedMatch: { tier: '高优候选', itemId, strong: true },
    sourceFit: { trial: true, corroborated: true } };
  const pair = [row, { ...row, id: 'b'.repeat(64) }];
  const visual = { ...row, sourceFit: { trial: true, corroborated: false } };
  const conflict = { ...row, sourceFit: { trial: false, corroborated: false } };
  assert.deepEqual(trialSources([visual, conflict, ...pair, { ...row, state: '暂缓' }], itemId), pair);
  assert.deepEqual(trialSources([visual, conflict], itemId), [visual]);
  assert.deepEqual(trialSources(pair, '123456789'), []);
});

test('automatic trial keeps one resolved product and form', () => {
  const source = (key, name, form) => ({
    ...base, id: key.repeat(64), sourceFit: { trial: true, corroborated: true },
    selectedMatch: { itemId, strong: true, tier: '高优候选', canonical_product: name, product_form: form },
  });
  const pair = [source('a', '坚果', '带壳'), source('b', '坚果', '带壳')];
  const rows = [pair[0], source('c', '坚果', '去壳'), source('d', '果仁', '去壳'), pair[1]];
  assert.deepEqual(trialSources(rows, itemId), pair);
});

test('a perfect reference score cannot bypass a review, wrong item or missing view', () => {
  const row = { ...base, sourceFit: { trial: true, corroborated: true } };
  const match = { tier: '高优候选', itemId, strong: false, visualScore: 1, secondFrame: 0.94 };
  const rejected = [match, { ...match, strong: true, itemId: 'other' },
    { ...match, strong: true, tier: '待补查' }, { ...match, strong: true, tier: '冲突排除' }]
    .map(selectedMatch => ({ ...row, selectedMatch }));
  const valid = { ...row, id: 'a'.repeat(64), selectedMatch: { ...match, strong: true } };
  assert.deepEqual(trialSources(rejected, itemId), []);
  assert.deepEqual(trialSources([...rejected, valid], itemId), [valid]);
});

test('only one same-product group enters a real edit, never unrelated, held or unavailable footage', () => {
  const invalid = [{ bound: '20000000001' }, { conflict: true }, { ids: ['20000000001'] }, { state: '暂缓' },
    { state: '已解除' }, { state: '需重审' }, { process: { indexState: 'queued' } }, { usage: '' }];
  assert.deepEqual(select([base, ...invalid.map(change => ({ ...exact, ...change })), exact], product),
    { exact: true, rows: [exact] });
  assert.equal(select([{ ...base, ids: [itemId], group: '牛轧糖-' + itemId }], product).exact, true);
  assert.deepEqual(select([base], product), { exact: false, rows: [base] });
});

test('ingredient and other sweet snacks never trigger an automatic nougat edit', () => {
  const other = ['花生', '沙琪玛', '雪花酥', '奶粉'].map(category => ({ ...base, category, labels: [category] }));
  assert.deepEqual(select(other, product).rows, []);
  assert.equal(subject(other, product), '牛轧糖');
  assert.deepEqual(select([{ ...base, choices: [{ id: itemId, risk: '配料' }] }], product).rows, []);
});

test('local-only selection cannot generate an uploadable job even with an exact match', async t => {
  const storage = cache();
  let posts = 0;
  t.mock.method(global, 'fetch', async (path, options) => {
    if (options.method === 'POST') {
      assert.equal(path, '/assist/jobs');
      posts += 1;
      assert.equal(JSON.parse(options.body.get('brief')).preview_only, true);
      assert.equal(JSON.parse(storage.getItem('assist-active')).localOnly, true);
      return Response.json({ job_id: options.headers['X-Workflow-Id'] });
    }
    if (path.startsWith('/jobs/')) {
      return Response.json({ state: 'ready', file: '成片-' + path.split('/').pop() + '.mp4' });
    }
    return Response.json({ groups: [itemId], materialIds: [base.id] });
  });
  const result = await cut({ ...product, localOnly: true }, { exact: true, rows: [exact] },
    () => {}, () => true, storage);
  assert.equal(result.verified, false);
  assert.equal(posts, 1);
});

test('do not infer a store across shops or accept a renamed product', async t => {
  let multi = true;
  t.mock.method(global, 'fetch', async path => Response.json(path === '/materials/status' ?
    { shops: multi ? ['甲', '乙'] : ['甲'] } : { products: { [itemId]: { name: '其他商品' } } }));
  await assert.rejects(inventory(product), /店铺/);
  multi = false;
  await assert.rejects(inventory(product), /变化/);
});

test('a lost job response is recovered without a second export, and stale selections stop before render', async t => {
  let exports = 0;
  let active = true;
  const storage = cache();
  t.mock.method(global, 'fetch', async (path, options) => {
    if (path === '/assist/jobs' && options.method === 'POST') {
      const brief = JSON.parse(options.body.get('brief'));
      assert.ok(brief.local_cut && !brief.fill_from_library && !brief.preview_only);
      assert.equal(options.body.get('itemId'), itemId);
      exports += 1;
      throw new Error('connection reset');
    }
    if (path.startsWith('/jobs/')) {
      return Response.json({ state: 'ready', file: '成片-20261221-110000-' + path.split('/').pop() + '.mp4' });
    }
    assert.ok(path.startsWith('/guanghe/'));
    return Response.json({ groups: [itemId], materialIds: [base.id] });
  });
  const run = () => cut(product, { exact: true, rows: [exact] }, () => {}, () => active, storage);
  assert.ok((await run()).verified);
  assert.ok((await run()).verified);
  active = false;
  assert.equal(await cut(product, { exact: true, rows: [exact] }, () => {}, () => active, cache()), undefined);
  assert.equal(exports, 1);
});

test('one submission uses the returned job_id and never polls another task', async t => {
  const paths = [];
  let mismatch = false;
  t.mock.method(global, 'fetch', async (path, options) => {
    paths.push(path);
    if (path === '/assist/jobs') {
      const id = options.headers['X-Workflow-Id'];
      assert.match(id, /^[0-9a-f]{32}$/);
      return Response.json({ job_id: mismatch ? 'wrong' : id, state: 'running' }, { status: 202 });
    }
    if (path.startsWith('/jobs/')) {
      assert.equal(options.method, undefined);
      return Response.json({ state: 'ready', file: '成片-20261221-110000-' + path.split('/').pop() + '.mp4' });
    }
    return Response.json({ groups: [itemId], materialIds: [base.id] });
  });
  const run = () => cut(product, { exact: true, rows: [exact] }, () => {}, () => true, cache());
  const movie = await run();
  assert.deepEqual(paths, ['/assist/jobs', '/jobs/' + movie.key, '/guanghe/' + movie.key]);
  mismatch = true;
  await assert.rejects(run(), /任务编号不一致/);
  assert.equal(paths.length, 4);
});

test('a legacy timeout gives a recovery step without retrying the job', async t => {
  let submits = 0;
  t.mock.method(global, 'fetch', async (path, options) => {
    if (path === '/assist/jobs') {
      submits += 1;
      return Response.json({ job_id: options.headers['X-Workflow-Id'] }, { status: 202 });
    }
    assert.ok(path.startsWith('/jobs/'));
    return Response.json({ state: 'failed', message: '处理失败。TimeoutExpired' });
  });
  const run = cut(product, { exact: true, rows: [exact] }, () => {}, () => true, cache());
  await assert.rejects(run, error => {
    assert.match(error.message, /超时.*成片记录.*重试/);
    assert.doesNotMatch(error.message, /Timeout/);
    return true;
  });
  assert.equal(submits, 1);
});

test('per-edit evidence takes priority without promoting trial rows or mixing groups', () => {
  const trial = { ...base, selectedMatch: { itemId, strong: true, tier: '高优候选' } };
  const approved = { ...trial, deliveryGroup: itemId };
  const foreign = { ...trial, deliveryGroup: 'other' };
  const otherGroup = { ...trial, deliveryGroup: '另一组-' + itemId };
  assert.deepEqual(select([trial, foreign, approved, otherGroup], product), { exact: true, rows: [approved] });
  assert.equal(select([trial, foreign, { ...approved, usage: '' }], product).exact, false);
});

test('only explicit reviewable sources allow a local manual trial', async t => {
  const row = { ...base, sourceFit: { manual: true, trial: false }, selectedMatch: { itemId, tier: '待补查' } };
  assert.equal(canPreview(row, itemId, true), true);
  const suspended = { ...row, sourceFit: { manual: false, trial: false } };
  assert.equal(visible(suspended, itemId, true), true);
  assert.equal(canPreview(suspended, itemId, true), false);
  assert.deepEqual(trialSources([row], itemId), []);
  assert.equal(canPreview({ ...row, usage: '' }, itemId, true), false);
  const formal = { ...row, deliveryGroup: itemId, sourceFit: { formalOnly: true, trial: false },
    selectedMatch: { itemId, tier: '高优候选' } };
  assert.equal(select([formal], product).exact, true);
  assert.equal(canPreview(formal, itemId, true), false);
  const fetch = t.mock.method(global, 'fetch', async () => {
    throw new Error('unexpected submission');
  });
  for (const selection of [{ rows: [row] }, { rows: [formal], specified: true }, { rows: [formal], exact: true }]) {
    await assert.rejects(cut({ ...product, localOnly: true }, selection, () => {}, () => true, cache()), /变化/);
  }
  assert.equal(fetch.mock.callCount(), 0);
});

test('restore checks shop, product, source revision and use after a review change', () => {
  const row = { ...base, stamp: 'now', sourceFit: { manual: true, trial: false },
    selectedMatch: { itemId, tier: '待补查' } };
  const data = { rows: [row], sourceVersion: 'current', shop: '甲' };
  const task = { ...product, shop: '甲', ids: [row.id], stamps: ['now'], exact: false, manual: true, version: 'current' };
  assert.deepEqual(restoreRows(task, data, product), [row]);
  for (const change of [{ manual: false }, { exact: true }, { version: 'old' }, { stamps: ['old'] }, { shop: '乙' }]) {
    assert.deepEqual(restoreRows({ ...task, ...change }, data, product), []);
  }
  assert.deepEqual(restoreRows(task, { ...data, rows: [{ ...row, usage: '' }] }, product), []);
  assert.equal(receiptMatches(task, { ...task, item: itemId, preview: true }), true);
  assert.equal(receiptMatches(task, { ...task, item: itemId, preview: false }), false);
});

test('a revoked retry drops the prior receipt without exporting or fetching a movie', async t => {
  const storage = cache();
  const task = { key: 'e'.repeat(32), cache: 'previous', version: 'v', itemId, ids: [base.id] };
  storage.setItem('assist-active', JSON.stringify(task));
  storage.setItem(task.cache, task.key);
  const fetch = t.mock.method(global, 'fetch', async path => {
    assert.equal(path, '/jobs/' + task.key + '?assist=true');
    return Response.json({ detail: '授权已变化' }, { status: 409 });
  });
  await assert.rejects(follow(task, () => {}, () => true, storage), /授权已变化/);
  assert.equal(storage.getItem('assist-active'), undefined);
  assert.equal(storage.getItem(task.cache), undefined);
  assert.equal(fetch.mock.callCount(), 1);
});

test('late shop response cannot start sync after switching product', async t => {
  let release;
  const waiting = new Promise(resolve => {
    release = resolve;
  });
  const fetch = t.mock.method(global, 'fetch', () => waiting);
  let active = true;
  const previous = inventory(product, () => active);
  active = false;
  release(Response.json({ shops: ['甲'], sourceSearch: true }));
  assert.equal(await previous, undefined);
  assert.equal(fetch.mock.callCount(), 1);
});

test('evidence shows the detailed reasons once without conflating the compatibility count', () => {
  const result = evidenceText({ sourceGapCounts: { identity: 9 },
    sourceEvidence: { identity: 1, detail: 2, context: 3, conflict: 3, usage: 0, formal_only: 1 } });
  assert.equal(result, '主体或多帧证据不足 1 条，缺指定形态实拍 2 条，仅搭配或制作关系 3 条，主品、形态或限定冲突 3 条，缺有效正式组或独立试剪证据 1 条');
});

test('publisher distinguishes empty form, prior product and unsaved work', t => {
  const { inspectForm } = require('./form.cjs');
  const data = new Map();
  global.document = {
    documentElement: { dataset: {} }, body: { innerText: '关联商品 添加商品' },
    querySelectorAll: selector => data.get(selector.split(',')[0]) || [],
  };
  t.after(() => { delete global.document; });
  assert.deepEqual(inspectForm(), { ready: true, dirty: false, occupied: false });
  const node = { innerText: '1/6', getClientRects: () => [1] };
  data.set('span', [node]);
  assert.equal(inspectForm().occupied, true);
  data.set('input:not([type])', [{ ...node, value: '保留草稿' }]);
  assert.equal(inspectForm().dirty, true);
  data.clear();
  document.documentElement.dataset.jxUpload = 'pending';
  assert.equal(inspectForm().dirty, true);
  data.set('[role=dialog]', [node]);
  assert.equal(inspectForm().ready, false);
});
