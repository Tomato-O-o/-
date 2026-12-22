'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { matchMovies, pickMatch, selectionForProduct } = require('./matches.cjs');

const product = { itemId: '1107300200225', name: '牛轧糖' };
const other = '1014973779665';
const draft = { ...product, shop: '示例店', revision: 3, checked: true, rights: true, fingerprint: 'fixture',
  verifiedGroup: product.itemId, title: '试吃', description: '示例文案' };
const valid = { draft, groups: [product.itemId], status: '本机初检通过', issues: [], blockers: [], fingerprint: 'fixture' };
const key = index => String(index).repeat(32);
function matches(details, submitted = []) {
  const rows = details.map((item, index) => ({ key: key(index), draft: item.draft, goal: '牛轧糖' }));
  const history = rows.map((row, index) => ({ file: '成片-' + row.key + '.mp4',
    platform: { state: submitted.includes(index) ? '通过' : '未送审' },
    sources: [{ sku: details[index].groups[0] }] }));
  return matchMovies('', product, async url => {
    if (url === '/history') {
      return Response.json(history);
    }
    if (url === '/guanghe/list') {
      return Response.json(rows);
    }
    const index = rows.findIndex(row => '/guanghe/' + row.key === url);
    assert.ok(index >= 0 && !submitted.includes(index));
    return Response.json(details[index]);
  });
}

test('exclude wrong original, conflicting draft, mixed sources, blocked and previously submitted videos', async () => {
  const result = await matches([{ ...valid, groups: [other], draft: { ...draft, verifiedGroup: other } },
    { ...valid, draft: { ...draft, itemId: other } }, { ...valid, groups: [other, product.itemId] },
    { ...valid, blockers: ['未授权'] }, valid], [4]);
  assert.deepEqual(result, []);
});

test('only the ready version qualifies, incomplete same-product draft never uploads', async () => {
  const pending = { ...valid, draft: { ...draft, rights: false }, issues: ['待授权'] };
  assert.deepEqual((await matches([pending, valid])).map(row => row.key), [key(1)]);
  const rows = await matches([pending, { ...valid, draft: null, issues: ['无草稿'] }]);
  assert.deepEqual(rows.map(row => row.issue), ['待授权', '无草稿']);
  const frame = {};
  const choice = { product, token: 1, expires: 500, frame, matches: rows };
  assert.equal(pickMatch(choice, { token: 1, movie: key(0) }, frame, 1), null);
  const saved = { shop: draft.shop, revision: 4, fingerprint: valid.fingerprint };
  const request = { token: 1, movie: key(0), saved };
  assert.deepEqual(pickMatch(choice, request, frame, 1), saved);
  for (const override of [{ revision: 3 }, { shop: '其他店铺' }, { fingerprint: 'changed' }]) {
    assert.equal(pickMatch(choice, { ...request, saved: { ...saved, ...override } }, frame, 1), null);
  }
});

test('only the clicked key may be used in this selection, frame and time window', async () => {
  const rows = await matches([valid, { ...valid, draft: { ...draft, revision: 7 } }]);
  const frame = {};
  const choice = { product, frame, token: 3, expires: 500, matches: rows };
  const term = { movie: key(1), token: 3 };
  assert.equal(rows.length, 2);
  assert.deepEqual(pickMatch(choice, term, frame, 1), { shop: '示例店', revision: 7 });
  assert.equal(pickMatch(choice, term, frame, 500), null);
  assert.equal(pickMatch(choice, term, {}, 1), null);
  assert.equal(pickMatch(choice, { ...term, token: 2 }, frame, 1), null);
  assert.equal(pickMatch(choice, { ...term, movie: key(2) }, frame, 1), null);
});

test('preview is local only even with explicit form intent and a verified draft', async () => {
  const { checkDraft } = require('./autofill.cjs');
  const form = { ...product, preview: true, title: draft.title, description: draft.description,
    revision: draft.revision, shop: draft.shop };
  const info = { ...valid, status: '仅供预览', issues: ['未通过初检'], blockers: ['画面'],
    formEligible: true, importAuthorized: true, fillOffer: form };
  const rows = await matches([info]);
  assert.deepEqual(rows, []);
  const frame = {};
  assert.equal(pickMatch({ product, token: 1, frame, expires: 100, matches: rows },
    { token: 1, movie: key(0) }, frame, 0), null);
  assert.throws(() => checkDraft(info, product, draft));
  assert.throws(() => checkDraft(info, product, { ...draft, form }));
  const approved = { ...form, preview: false };
  const clean = { ...valid, draft: { ...draft, declaration: '待确认' }, fillOffer: approved,
    formEligible: true, importAuthorized: true };
  assert.equal(checkDraft(clean, product, { ...draft, form: approved }), clean.draft);
  assert.equal((await matches([clean]))[0].form.preview, false);
  for (const change of [{ formEligible: false }, { importAuthorized: false }, { fillOffer: null },
    { draft: { ...draft, description: '旧稿' } }, { groups: [other] }]) {
    assert.throws(() => checkDraft({ ...clean, ...change }, product, { ...draft, form: approved }));
  }
});

test('prefer the highest quality unsubmitted version, break ties by time, never reuse a reserved upload', async () => {
  const order = await matches([63, 96, 100, 0].map(qualityScore => ({ ...valid, qualityScore })), [2]);
  assert.deepEqual(order.map(row => row.score), [96, 63, 0]);
  const items = [0, 1, 2].map(index => ({ key: key(index), stamp: String(index), draft }));
  const entries = items.map(row => ({ file: '成片-' + row.key + '.mp4', platform: { state: '未送审' } }));
  const get = async path => Response.json(path === '/history' ? entries : path === '/guanghe/list' ? items : valid);
  assert.deepEqual((await matchMovies('', product, get, new Set([key(2)]))).map(row => row.key), [key(1), key(0)]);
  await assert.rejects(matchMovies('', product, get, new Set(items.map(row => row.key))), /已有上传记录/);
});

test('an attempted upload keeps local selection and current product image across categories', async () => {
  for (const [index, name] of ['芝麻调味酱', '果干', '燕麦片', '手工挂面'].entries()) {
    const selected = { name, itemId: String(10100000000 + index), imageUrl: 'https://img.alicdn.com/test.jpg' };
    const movie = { key: key(index), draft: selected };
    const read = async path => Response.json(path === '/history' ? [] : [movie]);
    const response = await selectionForProduct(selected, p => matchMovies('', p, read, new Set([movie.key])));
    assert.deepEqual(response.matches, []);
    assert.equal(response.localOnly, true);
    assert.equal(response.imageUrl, selected.imageUrl);
    assert.equal(response.itemId, selected.itemId);
    assert.match(response.notice, /不会重复上传/);
    assert.equal(pickMatch({ ...response, token: 7, expires: 10 }, { token: 7, movie: movie.key }, undefined, 1), null);
  }
  const normal = await selectionForProduct(product, async () => [valid]);
  assert.deepEqual(normal.matches, [valid]);
  assert.equal(normal.localOnly, undefined);
  await assert.rejects(selectionForProduct(product, async () => {
    throw new Error('该商品已有上传记录之外的错误');
  }), /之外的错误/);
});
