'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { worksUrl, isWorks, readWorks, changesFor, syncWorks } = require('./works.cjs');

const id = '9820000000000009';
const title = '一件商品的演示标题';
const time = '2026-12-21 15:06:24';
const work = { id, title, time, seconds: 12, label: '公域审核中', online: '' };
const file = '成片-20261221-110847-' + 'a'.repeat(32) + '.mp4';
const listing = { shop: '示例店', itemId: '9876543210', name: '示例', videoId: id, status: '待核对' };
const history = [{ file, platform: { revision: 1, state: '审核中', listing } }];
const candidate = { item: { file, platform: { revision: 0, state: '未送审' } },
  start: Date.parse('2026-12-21T15:01:42+08:00'), draft: { ...listing, title }, seconds: 12 };

test('only the official works URL is eligible', () => {
  assert.ok(isWorks(worksUrl + '?filter=all'));
  for (const other of ['invalid', worksUrl + '/other', worksUrl.replace('https:', 'http:'),
    worksUrl.replace('taobao.com', 'taobao.com.invalid'), worksUrl.replace('https://', 'https://someone@')]) {
    assert.equal(isWorks(other), false);
  }
});

test('duration and title nested in first cell do not hide the adjacent audit state', t => {
  const visible = () => [1];
  const row = { getClientRects: visible };
  const nested = { getClientRects: visible };
  const cell = (parent, innerText) => ({ closest: () => parent, getClientRects: visible, innerText });
  const info = title + '\nID:' + id + ' | ' + time + '\n0 0 0 0';
  const parts = [cell(nested, '00:12'), cell(nested, info)];
  nested.querySelectorAll = () => parts;
  const status = cell(row, '公域审核中');
  row.querySelectorAll = () => [cell(row, '00:12\t' + info), ...parts, status, cell(row, '编辑 数据')];
  const before = global.document;
  t.after(() => { global.document = before; });
  global.document = { querySelectorAll: () => [row, nested] };
  assert.deepEqual(readWorks(), [work]);
  status.innerText = '公域审核通过 公域审核不通过';
  assert.deepEqual(readWorks(), []);
  status.innerText = '作品违规';
  assert.deepEqual(readWorks(), []);
});

test('unbound works require a unique verified receipt, duration, timestamp and title', () => {
  const plan = changesFor([work], [], [candidate]);
  assert.equal(plan.matched, 1);
  assert.deepEqual(plan.changes[0].data, { revision: 0, state: '审核中', reason: '', listing });
  assert.equal(changesFor([work], [], []).matched, 0);
  assert.equal(changesFor([work], [], [candidate, candidate]).matched, 0);
  assert.equal(changesFor([work, { ...work, id: '9999999999' }], [], [candidate]).matched, 0);
  for (const override of [{ id: 123 }, { title: '' }, { seconds: 13 }, { label: '未知' },
    { time: '2026-12-21 14:00:00' }, { time: '2026-12-21 17:00:00' }]) {
    assert.equal(changesFor([{ ...work, ...override }], [], [candidate]).matched, 0);
  }
});

test('bound works match by exact ID, preserve decisions and distinguish approval from listing', () => {
  const approved = { ...work, label: '公域审核通过', title: '更新标题' };
  assert.equal(changesFor([work], history, []).changes.length, 0);
  assert.equal(changesFor([approved, approved], history, []).matched, 0);
  assert.equal(changesFor([{ ...approved, id: '9820000000000008' }], history, []).matched, 0);
  const next = changesFor([approved], history, []).changes[0].data;
  assert.equal(next.state, '通过');
  assert.equal(next.listing.status, '待核对');
  assert.equal(changesFor([work], [{ file, platform: next }], []).changes.length, 0);
  assert.equal(changesFor([{ ...approved, online: '已上架' }], history, []).changes[0].data.listing.status, '已上架');
  assert.equal(changesFor([{ ...work, label: '公域审核不通过' }], history, []).changes[0].data.state, '驳回');
});

test('stale page and conflict cannot silently overwrite a decision or trigger another write', async () => {
  let writes = 0;
  const fetchLocal = async (url, options) => {
    if (url.endsWith('/history')) {
      return Response.json(history);
    }
    if (url.endsWith('/guanghe/list')) {
      return Response.json([]);
    }
    assert.equal(options.method, 'POST');
    assert.equal(JSON.parse(options.body).revision, 1);
    writes += 1;
    return new Response('', { status: 409 });
  };
  const rows = [{ ...work, label: '公域审核通过' }];
  let first = true;
  const stale = await syncWorks('http://localhost', rows, () => {
    const current = first;
    first = false;
    return current;
  }, fetchLocal);
  assert.equal(stale.saved, 0);
  assert.equal(writes, 0);
  const conflict = await syncWorks('http://localhost', rows, () => true, fetchLocal);
  assert.equal(conflict.saved, 0);
  assert.equal(conflict.failed, 1);
  assert.equal(writes, 1);
});

test('pending ID outside first page is found and a new decision is written exactly once', async () => {
  let writes = 0;
  const records = structuredClone(history);
  const local = async (url, options) => {
    if (url.endsWith('/history')) {
      return Response.json(records);
    }
    if (url.endsWith('/guanghe/list')) {
      return Response.json([]);
    }
    assert.ok(url.endsWith('/history/' + 'a'.repeat(32) + '/review'));
    const payload = JSON.parse(options.body);
    assert.equal(payload.revision, records[0].platform.revision);
    assert.equal(payload.listing.videoId, id);
    records[0].platform = { ...payload, revision: payload.revision + 1 };
    writes += 1;
    return Response.json(records[0].platform);
  };
  const sync = row => syncWorks('http://localhost', [row], () => true, local);
  assert.deepEqual((await sync({ ...work, id: '9820000000000008' })).missing, [id]);
  assert.equal((await sync(work)).saved, 0);
  const approved = { ...work, label: '公域审核通过' };
  assert.equal((await sync(approved)).saved, 1);
  assert.equal((await sync(approved)).saved, 0);
  assert.equal(writes, 1);
  assert.equal(records[0].platform.state, '通过');
  assert.equal(records[0].platform.listing.status, '待核对');
});

test('a full published description also matches uniquely, conflicting item and partial copy do not', () => {
  const description = '一起看看实物的颜色和细节。 #陈皮瓜子 #实物展示';
  const proof = { ...candidate, draft: { ...candidate.draft, description } };
  const row = { ...work, title: description, itemId: candidate.draft.itemId };
  assert.equal(changesFor([row], [], [proof]).changes.length, 1);
  assert.equal(changesFor([{ ...row, itemId: '12345678' }], [], [proof]).changes.length, 0);
  assert.equal(changesFor([{ ...row, title: description.slice(0, 8) }], [], [proof]).changes.length, 0);
  assert.equal(changesFor([work, { ...row, id: '9999999999' }], [], [proof]).changes.length, 0);
});
