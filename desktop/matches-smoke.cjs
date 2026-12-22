'use strict';

// Isolated UI fixture. Only the local fixture server receives requests.
const { app, BrowserWindow } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { setTimeout: wait } = require('node:timers/promises');

app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'jianxu-match-test-')));
const web = file => fs.readFileSync(path.join(__dirname, '../web', file), 'utf8');
const product = { itemId: '1107300200225', name: '牛轧糖' };
const rows = ['a', 'b'].map((letter, index) => ({ key: letter.repeat(32), goal: '牛轧糖 ' + (index + 1),
  title: '成片' + letter, stamp: '20261221-110000' }));
const mock = `<script>
window.requests = [];
window.actions = [];
window.jianxuBrowser = {
  onStatus() {}, onShop() {},
  async action(op, arg) {
    if (op === 'session-info') return {assist:true, picker:true, generatedFill:true};
    if (op === 'picker') window.pickerOpened = true;
    if (op === 'watch-product') return window.requests.shift() || {};
    if (op === 'fill-product') {
      window.actions.push(arg);
      return {message:'模拟填入'};
    }
    return {};
  }
};
</script>`;
let previewForm;
let revision = 1;
let edits = 0;
let p2 = false;
const batches = [];
let job = '';
let exporting = true;
let passed = false;
let created;
const generated = () => ({ fillOffer: previewForm, draft: created || null, issues: [], importAuthorized: true, fingerprint: 'rendered',
  groups: [product.itemId], materialIds: [fixture.id], blockers: passed ? [] : ['画面重复'],
  lines: ['牛轧糖切开看', '看看里面的花生'], warnings: [], originals: [fixture.name] });
const fixture = { id: 'f'.repeat(64), name: '原片.mp4', video: true, category: '花生', usage: '导入授权',
  labels: ['花生'], choices: [{ id: product.itemId, risk: '' }], ids: [], process: { indexState: 'ready' } };
const server = http.createServer((request, response) => {
  const route = request.url.split('?')[0];
  if (route === '/materials/status') {
    response.end(JSON.stringify({ shops: ['示例店'], sourceSearch: true }));
  } else if (route === '/materials/sync' && p2) {
    const candidates = ['b', 'c'].map(letter => ({
      ...fixture, id: letter.repeat(64), name: letter + '.mp4', token: letter.repeat(64),
      bound: batches.length ? product.itemId : '',
      selectedMatch: { itemId: product.itemId, tier: '高优候选', visualScore: 0.723 },
      sourceFit: { rank: 1, reason: '品名待核' },
    }));
    response.end(JSON.stringify({
      shop: '示例店', batchBinding: true, sourceTerm: '牛轧糖', sourceSummary: '排除冲突 1 条',
      time: '2026-12-21', products: { [product.itemId]: { name: product.name, updated: '2026-12-21' } },
      rows: [...candidates, { ...fixture, selectedMatch: { itemId: product.itemId, tier: '冲突排除' } }],
    }));
  } else if (route === '/materials/bind-batch') {
    let body = '';
    request.setEncoding('utf8');
    request.on('data', chunk => { body += chunk; });
    request.on('end', () => {
      const batch = JSON.parse(body);
      batches.push(batch);
      response.end(JSON.stringify({ count: batch.rows.length, rows: batch.rows.map(row =>
        ({ ...row, state: '人工绑定', bound: product.itemId })) }));
    });
  } else if (route === '/materials/sync') {
    response.end(JSON.stringify({ shop: '示例店', products: {}, sourceTerm: '牛轧糖', rows: [
      { ...fixture, sourceFit: null }, { ...fixture, id: 'c'.repeat(64), name: '牛轧糖实拍.mp4',
        category: '牛轧糖', sourceFit: { rank: 1, reason: '文件名含「牛轧糖」', trial: false } },
    ] }));
  } else if (route === '/library/select') {
    response.end(JSON.stringify([fixture]));
  } else if (route === '/assist/jobs' && request.method === 'POST') {
    edits += 1;
    job = request.headers['x-workflow-id'];
    response.statusCode = 202;
    response.end(JSON.stringify({ job_id: job, state: 'running' }));
  } else if (route.startsWith('/jobs/') && exporting) {
    response.end(JSON.stringify({ state: 'running', percent: 1, message: '规划中' }));
  } else if (route.startsWith('/jobs/')) {
    response.end(JSON.stringify({ state: 'ready', file: '成片-20261221-110000-' + job + '.mp4' }));
  } else if (job && route === '/guanghe/' + job) {
    response.end(JSON.stringify(generated()));
  } else if (job && route === '/guanghe/' + job + '/draft' && request.method === 'POST') {
    let body = '';
    request.setEncoding('utf8');
    request.on('data', chunk => { body += chunk; });
    request.on('end', () => {
      created = { ...JSON.parse(body), ...product, url: product.itemId, revision: 1, updated: '2026' };
      response.end(JSON.stringify(generated()));
    });
  } else if (route === '/guanghe/product') {
    response.end(JSON.stringify({ ...product, url: product.itemId }));
  } else if (route === '/guanghe') {
    response.setHeader('Content-Type', 'text/html;charset=utf-8');
    response.end(web('guanghe.html').replace('<head>', '<head>' + mock));
  } else if (/^\/web\/[\w-]+\.(js|css)$/.test(route)) {
    response.setHeader('Content-Type', route.endsWith('js') ? 'application/javascript' : 'text/css');
    response.end(web(route.slice(5)));
  } else if (/^\/guanghe\/[ab]{32}(\/draft)?$/.test(route)) {
    if (request.method === 'POST') revision += 1;
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify({ draft: { ...product, shop: '测试店铺', url: product.itemId, title: '内容',
      description: '正文', revision, channel: '逛逛', declaration: '含AI生成内容', checked: true, rights: revision > 1,
      fingerprint: 'fixture', updated: '2026' }, groups: [product.itemId], issues: [], blockers: [], originals: [],
      warnings: [], lines: [], fingerprint: 'fixture', file: 'video.mp4', fillOffer: previewForm }));
  } else {
    response.writeHead(404).end();
  }
});

app.whenReady().then(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const win = new BrowserWindow({ show: false, width: 1520, height: 900, webPreferences: {
    sandbox: true, backgroundThrottling: false, contextIsolation: true, nodeIntegration: false,
  } });
  const run = source => win.webContents.executeJavaScript(source);
  const load = () => win.loadURL('http://127.0.0.1:' + server.address().port + '/guanghe?movie=' + rows[0].key);
  const send = (token, matches) => run('requests.push(' + JSON.stringify({ token, matches, ...product }) + ')');
  const until = async condition => {
    for (let attempt = 0; attempt < 55; attempt += 1) {
      if (await run(condition)) return;
      await wait(80);
    }
    throw new Error(condition + ' · ' + await run('document.body.innerText.slice(0, 350)'));
  };
  await load();
  await until("document.body.classList.contains('productAssist')");
  assert.equal(await run("document.querySelector('aside').offsetHeight + el('shopResults').offsetHeight + el('editor').offsetHeight"), 0);
  await run("el('pickProduct').click()");
  await until('window.pickerOpened');
  await send(1, []);
  await until("el('matchCount').innerText === '0 条'");
  await until("el('chooseSources').open && el('sourceRows').children.length === 1");
  assert.ok(await run("el('cutSources').disabled"));
  assert.ok(await run("el('sourceRows').innerText.includes('牛轧糖实拍') && !el('sourceRows').innerText.includes('原片.mp4')"));
  await run("el('sourceRows').querySelector('input').click()");
  assert.ok(await run("!el('cutSources').disabled"));
  await run("el('browseSources').click()");
  assert.ok(await run("el('sourceRows').querySelectorAll('input:checked').length === 1 && !el('cutSources').disabled"));
  assert.equal(await run('actions.length'), 0);
  await send(2, rows.map(row => ({ ...row, issue: '需核对' })));
  await until("el('matchList').children.length === 1 && !el('editor').hidden");
  assert.ok(await run("el('cutPanel').hidden && !el('sourceRows').children.length"));
  assert.equal(await run('actions.length'), 0);
  await run("window.oldCard=el('matchList').lastChild;true");
  await send(3, []);
  await until("el('matchList').children.length === 0");
  await run("oldCard.click()");
  assert.equal(await run('actions.length'), 0);
  await send(4, rows.map((row, index) => ({ ...row, score: index ? 93 : 40 })));
  await until("el('matchList').children.length === 1 && actions.length === 1");
  await run("el('matchList').lastChild.click();el('matchList').firstChild.click()");
  await until('actions.length === 1');
  assert.deepEqual(await run('actions'), [{ movie: rows[1].key, token: 4 }]);
  await load();
  await send(5, rows.slice(0, 1));
  await until('actions.length === 1');
  assert.deepEqual(await run('actions'), [{ movie: rows[0].key, token: 5 }]);
  await load();
  await send(6, [{ ...rows[0], issue: '未授权' }]);
  await until("el('matchList').children.length === 1");
  await until("!el('editor').hidden");
  await run("el('saveAndFill').click()");
  await wait(100);
  assert.equal(await run('actions.length'), 0);
  assert.equal(revision, 1);
  await run("el('rights').click();el('saveAndFill').click()");
  await until('actions.length === 1');
  assert.deepEqual(await run('actions'), [{ movie: rows[0].key, token: 6,
    saved: { shop: '测试店铺', fingerprint: 'fixture', revision: 2 } }]);
  await load();
  fixture.bound = product.itemId;
  await send(7, []);
  await until("el('assistState').textContent.includes('规划中')");
  await load();
  await until("el('assistState').textContent.includes('规划中')");
  assert.equal(edits, 1);
  exporting = false;
  await until("!el('cutPreview').hidden && el('assistState').textContent.includes('画面重复')");
  assert.ok(await run("el('cutPreview').src.endsWith('/guanghe/" + job + "/video')"));
  assert.equal(edits, 1);
  assert.equal(await run('actions.length'), 0);
  await load();
  await until("!el('cutPreview').hidden && el('assistState').textContent.includes('画面重复')");
  assert.ok(await run("el('cutPreview').src.endsWith('/guanghe/" + job + "/video')"));
  assert.equal(edits, 1);
  assert.equal(await run('actions.length'), 0);
  await send(8, []);
  await wait(900);
  assert.equal(edits, 1);
  assert.equal(await run('actions.length'), 0);
  passed = true;
  fixture.stamp = 'updated-raw';
  await send(9, []);
  await until("!el('editor').hidden && !el('saveAndFill').hidden");
  assert.equal(await run("el('title').value"), '牛轧糖切开看');
  assert.equal(await run("el('description').value"), '牛轧糖切开看 看看里面的花生');
  assert.equal(await run("el('name').value"), product.name);
  assert.equal(await run("el('reference').value"), product.itemId);
  assert.equal(await run('actions.length'), 0);
  await run("el('checked').click();el('declaration').value='含AI生成内容';el('saveAndFill').click()");
  await until('actions.length === 1');
  assert.deepEqual(await run('actions'), [{ token: 9, movie: job, generated: true,
    saved: { shop: '示例店', revision: 1, fingerprint: 'rendered' } }]);
  assert.equal(created.rights, true);
  assert.equal(created.description, '牛轧糖切开看 看看里面的花生');
  assert.equal(edits, 2);
  await run('sessionStorage.clear()');
  await load();
  created = undefined;
  passed = false;
  previewForm = { ...product, preview: true, title: '实拍', description: '正文 #实物展示', revision: 0 };
  await send(11, []);
  await until("actions.length === 1 && el('matchList').innerText.includes('已填入')");
  assert.equal(edits, 3);
  assert.deepEqual(await run('actions'), [{ token: 11, movie: job, generated: true,
    form: { preview: true, fingerprint: 'rendered' } }]);
  process.stdout.write('PASS · exact sources -> one job -> preview with soft warnings -> automatic form, zero clicks\n');
  previewForm = undefined;
  p2 = true;
  exporting = true;
  delete fixture.bound;
  await run('sessionStorage.clear()');
  await load();
  await send(10, []);
  await until("el('sourceRows').querySelectorAll('input').length === 2");
  assert.ok(await run("el('sourceRows').innerText.includes('0.723') && !el('sourceRows').innerText.includes('原片.mp4')"));
  await run("el('sourceRows').firstChild.click()");
  assert.equal(await run("el('sourceRows').querySelectorAll('input:checked').length"), 2);
  await run("el('cutSources').click();el('cutSources').click()");
  await until("sessionStorage.getItem('assist-active') !== null");
  assert.equal(batches.length, 1);
  assert.equal(await run("el('sourceRows').querySelectorAll('input').length"), 0);
  assert.deepEqual(batches[0].rows.map(row => row.id), ['b'.repeat(64), 'c'.repeat(64)]);
  assert.equal(await run('actions.length'), 0);
  await run('sessionStorage.clear()');
  await load();
  previewForm = { ...product, preview: true, fingerprint: 'fixture', title: '实拍', description: '正文 #实物展示', revision: 1 };
  await send(15, [{ ...rows[0], form: previewForm }]);
  await until("actions.length === 1 && el('matchList').innerText.includes('已填入')");
  assert.equal(await run("el('autoUpload').checked && !el('autoUpload').disabled"), true);
  assert.equal(await run("el('assistState').innerText.includes('画质')"), true);
  await run("el('matchList').firstChild.click();el('matchList').firstChild.click()");
  await until("el('assistState').innerText.includes('请手动选一下音乐')");
  assert.equal(await run('actions.length'), 1);
  assert.deepEqual(await run('actions[0].form'), { preview: true, fingerprint: 'fixture' });
  process.stdout.write('PASS · P2 batch binding, generated draft and copy, resume during planning, auto-cut preview, deduplication, empty, product switch, stale click, multiple, double click, single, incomplete\n');
  app.exit(0);
}).catch(error => {
  process.stderr.write(error.stack + '\n');
  app.exit(1);
});
