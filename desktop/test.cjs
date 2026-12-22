'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const {
  localOrigin, publisher, login, home, browserAgent, allowed, isStage, isForm, isPublisher, candidates,
} = require('./policy.cjs');
const { guardForm, readShop } = require('./form.cjs');
const { validPlan, reserve, runTrial } = require('./trial.cjs');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');

test('single upload plan rejects invalid video, product and copy', () => {
  const plan = {
    movie: 'a'.repeat(32), digest: 'b'.repeat(64), fingerprint: 'c'.repeat(64),
    itemId: '123', product: '椰蓉', title: '字'.repeat(30), description: '字'.repeat(1000),
  };
  assert.ok(validPlan(plan));
  for (const override of [{ movie: '../abc' }, { itemId: '0' }, { itemId: 123 }, { digest: '' },
    { title: ' ' }, { title: plan.title + '字' }, { description: plan.description + '字' }]) {
    assert.equal(validPlan({ ...plan, ...override }), false);
  }
});

test('two concurrent attempts and a subsequent restart cannot reserve the same video twice', async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'jianxu-test-'));
  const file = path.join(dir, 'attempt.json');
  t.after(async () => {
    await fs.unlink(file);
    await fs.rmdir(dir);
  });
  const attempt = () => reserve(file, { movie: 'x', digest: 'y', itemId: '123' });
  const results = await Promise.allSettled([attempt(), attempt()]);
  assert.equal(results.filter(row => row.status === 'fulfilled').length, 1);
  await assert.rejects(attempt, { code: 'EEXIST' });
  assert.equal(JSON.parse(await fs.readFile(file, 'utf8')).itemId, '123');
});

test('only HTTPS platform pages can open in the embedded browser', () => {
  for (const domain of ['login.taobao.com', 'passport.taobao.com', 'detail.tmall.com', 'auth.alipay.com']) {
    assert.ok(allowed('https://' + domain));
  }
  for (const url of ['http://login.taobao.com', 'https://taobao.com.evil.example', 'https://nottaobao.com',
    'https://a@taobao.com', 'https://taobao.com:8443', localOrigin, 'file:///test', '', 'javascript:void(0)']) {
    assert.equal(allowed(url), false);
  }
});

test('the login entry returns to the official homepage, without nested publisher redirects', () => {
  assert.equal(new URL(login).origin, 'https://login.taobao.com');
  assert.equal(new URL(login).searchParams.get('redirectURL'), home);
  assert.equal(home, new URL(publisher).origin + '/');
  assert.ok(allowed(login) && !isPublisher(login) && !isStage(login) && !isForm(login));
});

test('the embedded pane uses the installed browser engine version without shell labels', () => {
  const standard = 'Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/154.0.0.0 Safari/537.36';
  const shell = standard.replace('Chrome', 'jianxu-guanghe/0.1.0 Chrome')
    .replace('Safari', 'Electron/45.8.2 Safari');
  assert.equal(browserAgent(shell), standard);
  assert.equal(browserAgent(standard), standard);
});

test('the local bridge, publisher and product form have distinct origins and paths', () => {
  const stage = localOrigin + '/guanghe?movie=123';
  const form = new URL(publisher).searchParams.get('pub_url');
  assert.ok(isPublisher(publisher));
  assert.ok(allowed(publisher));
  assert.ok(isStage(stage));
  assert.ok(isForm(form));
  assert.ok(!isStage(localOrigin + '/guanghe/'));
  assert.ok(!isForm(form.replace('huodong', 'login')));
  assert.ok(!isPublisher(publisher.replace('pubNew', 'other')));
  for (const url of ['', null, 'about:blank', 'https://login.taobao.com', 'invalid']) {
    assert.ok(!isForm(url) && !isStage(url) && !isPublisher(url));
  }
  assert.ok(!isStage(publisher) && !isPublisher(form) && !isForm(stage));
});

test('product candidates keep exact string IDs and only bounded display data', () => {
  const valid = { id: '1234567890123456789', name: ' 罐头 ', price: 2 };
  assert.deepEqual(candidates([null, valid, valid, { id: 123, name: 'x' },
    { id: '0', name: 'x' }, { id: '1', name: ' ' }, { id: '12345678901234567890', name: 'x' }]),
  [{ id: valid.id, name: '罐头' }]);
  assert.deepEqual(candidates(null), []);
  assert.equal(candidates([{ id: '2', name: 'a'.repeat(101) }])[0].name.length, 100);
});

function fixture(t, overrides) {
  for (const [key, value] of Object.entries(overrides)) {
    const original = Object.getOwnPropertyDescriptor(global, key);
    global[key] = value;
    t.after(() => {
      if (original) {
        Object.defineProperty(global, key, original);
      } else {
        delete global[key];
      }
    });
  }
}

test('preview blocks file input, publish, submit and drop while keeping search usable', t => {
  const buttons = ['立即发布', '定时发布', '搜索', '添加商品', '浏览'].map(innerText =>
    ({ innerText, type: innerText === '浏览' ? 'file' : 'button', style: {} }));
  const listeners = {};
  fixture(t, {
    document: {
      documentElement: { hasAttribute: () => false, setAttribute() {} },
      addEventListener(key, listener) { listeners[key] = listener; },
      querySelectorAll: () => buttons,
    },
    MutationObserver: class { observe() {} },
  });
  guardForm();
  assert.deepEqual(buttons.map(b => Boolean(b.disabled)), [true, true, false, false, true]);
  let blocked = 0;
  const event = { preventDefault() { blocked += 1; }, stopImmediatePropagation() {} };
  listeners.drop(event);
  listeners.submit(event);
  for (const button of buttons) {
    listeners.click({ ...event, target: { closest: () => button } });
  }
  assert.equal(blocked, 5);
});

test('trial accepts only the assigned synthetic drop and still blocks manual drop and submit', t => {
  const listeners = {};
  fixture(t, {
    document: {
      documentElement: { hasAttribute: () => false, setAttribute() {}, dataset: { jxUpload: '123' } },
      addEventListener(key, fn) { listeners[key] = fn; },
      querySelectorAll: () => [],
    },
    MutationObserver: class { observe() {} },
  });
  guardForm('123');
  let blocked = 0;
  const event = {
    isTrusted: false, preventDefault() { blocked += 1; }, stopImmediatePropagation() {},
    dataTransfer: { files: [{ name: 'jianxu-123.mp4', type: 'video/mp4' }] },
  };
  listeners.drop(event);
  assert.equal(blocked, 0);
  listeners.submit(event);
  listeners.drop({ ...event, isTrusted: true });
  event.dataTransfer.files[0].name = 'other.mp4';
  listeners.drop(event);
  assert.equal(blocked, 3);
});

test('trial stops on another clip, changed portal or failed preflight before file access', async t => {
  const plan = { movie: 'a'.repeat(32), digest: 'b'.repeat(64), itemId: '123' };
  const stage = { isDestroyed: () => false, getURL: () => localOrigin + '/guanghe?movie=other' };
  const remote = { isDestroyed: () => false, getURL: () => publisher };
  let calls = 0;
  const frame = {
    url: new URL(publisher).searchParams.get('pub_url'),
    async executeJavaScript() {
      calls += 1;
      return { error: '表单已有文案' };
    },
  };
  fixture(t, { fetch: () => assert.fail('unexpected file read') });
  const run = () => runTrial(plan, stage, remote, frame, () => assert.fail('unexpected progress'));
  assert.match((await run()).error, /页面已变化/);
  stage.getURL = () => localOrigin + '/guanghe?movie=' + plan.movie;
  remote.getURL = () => login;
  assert.match((await run()).error, /页面已变化/);
  assert.equal(calls, 0);
  remote.getURL = () => publisher;
  assert.match((await run()).error, /已有文案/);
  assert.equal(calls, 1);
});

test('shop search rejects other tabs and only reads visible official matching results', async t => {
  let selected = '其他商品';
  let clicks = 0;
  const visible = () => [1];
  const search = { getClientRects: visible, click() { clicks += 1; } };
  const dialog = {
    innerText: '本店商品',
    querySelector: selector => selector.includes('role=tab') ? { innerText: selected } : search,
    querySelectorAll: () => [
      { href: 'https://item.taobao.com/item.htm?id=123', innerText: '荔枝罐头', getClientRects: visible },
      { href: 'https://detail.tmall.com/item.htm?id=234', innerText: '芝麻丸', getClientRects: visible },
      { href: 'https://item.taobao.com/item.htm?id=345', innerText: '荔枝', getClientRects: () => [] },
      { href: 'https://other.example/item.htm?id=123', innerText: '荔枝罐头', getClientRects: visible },
    ],
  };
  class SearchInput {
    get value() { return this.term; }
    set value(text) { this.term = text; }
    dispatchEvent(event) { assert.equal(event.type, 'input'); }
  }
  const box = Object.assign(new SearchInput(), {
    placeholder: '输入商品关键词或商品ID', getClientRects: visible, closest: () => dialog,
  });
  fixture(t, { document: { querySelectorAll: () => [box] }, HTMLInputElement: SearchInput });
  assert.match((await readShop('read', '')).error, /切回本店/);
  selected = '本店商品';
  assert.equal((await readShop('read', '')).list.length, 2);
  assert.equal(clicks, 0);
  assert.deepEqual((await readShop('search', '123')).list, [{ id: '123', name: '荔枝罐头' }]);
  assert.deepEqual((await readShop('search', '芝麻')).list, [{ id: '234', name: '芝麻丸' }]);
  assert.equal(clicks, 2);
});

test('only the checked shop card supplies the photo to the matcher', async t => {
  const { watchProduct } = require('./autofill.cjs');
  const getClientRects = () => [1];
  const url = 'https://img.alicdn.com/imgextra/i1/123/nut.jpg';
  const photo = { src: url + '?size=200', getClientRects };
  const link = { href: 'https://item.taobao.com/item.htm?id=1046008697380', innerText: '纸皮核桃', getClientRects };
  const row = { querySelectorAll: key => ({ 'a[href]': [link], img: [photo] })[key] || [{}] };
  const modal = {
    innerText: '本店商品', querySelector: () => ({ innerText: '本店商品' }),
    querySelectorAll: () => [{ parentElement: row }],
  };
  const button = { innerText: '确定', getClientRects, closest: () => modal };
  fixture(t, { document: {
    addEventListener: (event, callback) => callback({ isTrusted: true, target: { closest: () => button } }),
    removeEventListener: () => undefined,
  } });
  const current = await watchProduct();
  assert.equal(current.imageUrl, url);
  assert.equal(current.itemId, '1046008697380');
});

test('picker forwards only an approved, query-free main photo address', () => {
  const item = { id: '1046008697380', name: '纸皮核桃' };
  const url = 'https://img.alicdn.com/imgextra/i1/123/example.jpg_400x400q90.jpg_.webp';
  assert.deepEqual(candidates([{ ...item, imageUrl: url }]), [{ ...item, imageUrl: url }]);
  for (const imageUrl of [url + '?a=1', 'https://other.com/test.jpg', 'http://localhost/a.jpg']) {
    assert.deepEqual(candidates([{ ...item, imageUrl }]), [item]);
  }
});

test('a linked product turns the add button into a quota, only checked official rows are picked', async t => {
  let open = false;
  let clicks = 0;
  const getClientRects = () => [1];
  const label = { innerText: '关联商品', children: [], getClientRects };
  const section = { innerText: '关联商品 1/6', contains: node => node === label };
  const counter = {
    innerText: '1 / 6', children: [], parentElement: section, getClientRects,
    closest: () => null, querySelector: () => null,
    click() {
      clicks += 1;
      open = true;
    },
  };
  function product(id, name, checked) {
    const anchor = { href: 'https://item.taobao.com/item.htm?id=' + id, innerText: name, getClientRects };
    const control = { matches: () => checked };
    anchor.parentElement = {
      querySelectorAll: selector => selector === 'a[href]' ? [anchor] : [control],
    };
    return anchor;
  }
  const links = [product('123', '饼干', true), product('234', '罐头', false)];
  const modal = {
    innerText: '本店商品', querySelector: () => null, querySelectorAll: () => links,
  };
  const box = { placeholder: '输入商品关键词或商品ID', getClientRects, closest: () => modal };
  const elements = [label, counter];
  fixture(t, { document: {
    querySelectorAll(selector) {
      if (selector.includes('searchbox')) {
        return open ? [box] : [];
      }
      return selector.includes('dialog') ? [] : elements;
    },
  } });
  assert.match((await readShop('search', '123')).error, /已有商品/);
  assert.equal(clicks, 0);
  const selected = await readShop('selected', '');
  assert.equal(clicks, 1);
  assert.deepEqual(selected.list, [{ id: '123', name: '饼干' }]);
  const candidatesPage = await readShop('read', '');
  assert.equal(candidatesPage.list.length, 2);
  assert.deepEqual(candidatesPage.picked, selected.list);
  assert.equal(clicks, 1);
  open = false;
  section.innerText = '关联商品 1/6 发布设置';
  assert.match((await readShop('read', '')).error, /＋号/);
  section.innerText = '关联商品 1/6';
  elements.push({ ...counter });
  assert.match((await readShop('read', '')).error, /＋号/);
  assert.equal(clicks, 1);
});

const { selectMovie, checkDraft, prepareUpload } = require('./autofill.cjs');

function assistFixture() {
  const product = { itemId: '12345678901', name: '测试商品', image: 'test.jpg' };
  const movie = 'a'.repeat(32);
  const draft = { name: product.name, itemId: product.itemId, verifiedGroup: product.itemId,
    checked: true, rights: true, shop: '测试店', revision: 1, title: '标题', description: '内容',
    fingerprint: 'a'.repeat(64) };
  const info = { draft, status: '本机初检通过', issues: [], blockers: [],
    groups: [product.itemId], fingerprint: draft.fingerprint };
  const stage = { isDestroyed: () => false, getURL: () => localOrigin + '/guanghe?movie=' + movie };
  const remote = { isDestroyed: () => false, getURL: () => publisher };
  const frame = { url: new URL(publisher).searchParams.get('pub_url'), executeJavaScript: async () => ({ ok: true }) };
  const expected = { shop: draft.shop, revision: 1 };
  const context = { movie, product, expected, stage, remote, frame, report() {} };
  return { movie, product, draft, expected, info, context };
}

test('automatic upload requires an exact product and an unambiguous approved version', () => {
  const { movie, product, draft, info, expected } = assistFixture();
  const first = { key: movie, draft };
  const second = { key: 'b'.repeat(32), draft };
  assert.equal(selectMovie([first], product, '').movie, movie);
  assert.equal(selectMovie([first, second], product, movie).movie, movie);
  assert.match(selectMovie([first, second], product, '').error, /多条/);
  assert.ok(selectMovie([first], { ...product, itemId: '785' }, movie).error);
  assert.equal(checkDraft(info, product, expected), draft);
  for (const invalid of [{ rights: false }, { checked: false }, { revision: 2 }, { name: '另一个商品' },
    { verifiedGroup: '' }, { itemId: '123' }, { shop: '其他店铺' }, { title: '' }, { description: '' }]) {
    assert.throws(() => checkDraft({ ...info, draft: { ...draft, ...invalid } }, product, expected));
  }
  assert.throws(() => checkDraft({ ...info, issues: ['不得送审'] }, product, expected));
  assert.throws(() => checkDraft({ ...info, fingerprint: 'b'.repeat(64) }, product, expected));
});

test('upload stops on changed authorization or earlier receipt, without sending the MP4', async () => {
  const { context, info } = assistFixture();
  let checks = 0;
  const actions = [];
  context.frame.executeJavaScript = async source => {
    actions.push(source.slice(-245));
    return { ok: true };
  };
  const fetch = async url => {
    if (url.endsWith('/video')) {
      return new Response('test', { headers: { 'content-length': '4', 'content-type': 'video/mp4' } });
    }
    checks += 1;
    return Response.json(checks === 2 ? { ...info, draft: { ...info.draft, rights: false } } : info);
  };
  const reserveAttempt = async () => { throw Object.assign(new Error(), { code: 'EEXIST' }); };
  const deps = { fetch, reserve: reserveAttempt };
  assert.match((await prepareUpload(context, deps)).error, /授权/);
  assert.match((await prepareUpload(context, deps)).error, /重复上传/);
  assert.ok(!actions.some(source => source.includes('["upload"')));
});

test('assist guard rejects scripts and requires a human click after successful readback', t => {
  const listeners = {};
  const root = { dataset: {}, hasAttribute: () => false, setAttribute() {} };
  fixture(t, {
    document: { documentElement: root, addEventListener(key, fn) { listeners[key] = fn; }, querySelectorAll: () => [] },
    MutationObserver: class { observe() {} },
  });
  guardForm('', true);
  let blocked = 0;
  const event = { target: { closest: () => ({ innerText: '立即发布' }) },
    preventDefault() { blocked += 1; }, stopImmediatePropagation() {} };
  listeners.click({ ...event, isTrusted: true });
  root.dataset.jxUpload = '123';
  root.dataset.jxReady = '123';
  listeners.click({ ...event, isTrusted: false });
  assert.equal(blocked, 2);
  listeners.click({ ...event, isTrusted: true });
  assert.equal(blocked, 2);
});
