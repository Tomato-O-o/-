'use strict';

// Offline fixture. No live profile, external calls, real shop, or actual publish action.
const { app, BrowserWindow } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { guardForm } = require('./form.cjs');
const { localOrigin, publisher } = require('./policy.cjs');
const { watchProduct, prepareUpload } = require('./autofill.cjs');

app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'jianxu-assist-smoke-')));
app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, webPreferences: {
    sandbox: true, contextIsolation: true, nodeIntegration: false, backgroundThrottling: false,
  } });
  const contents = win.webContents;
  const run = source => contents.executeJavaScript(source, true);
  const html = `<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'">
    <div role="dialog"><div role="tab" aria-selected="true">本店商品</div>
      <input role="searchbox">
      <div><input type="checkbox" checked><img src="https://example.invalid/picture.jpg_80x80.jpg" width="20" height="20">
        <a href="https://item.taobao.com/item.htm?id=12345678901">测试商品</a></div>
      <button id="confirm">确定</button></div>
    <section id="linked" hidden><label>关联商品</label>
      <img src="https://example.invalid/picture.jpg" width="20" height="20"><span>1/6</span></section>
    <input type="file" accept="video/mp4"><p id="progress"></p>
    <input placeholder="加个标题"><div contenteditable="true"><br></div><button id="publish">立即发布</button>`;
  await win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html));
  await run('(' + guardForm.toString() + ')("",true)');
  await run(`
    window.attempts = 0;
    window.published = 0;
    document.getElementById('confirm').onclick = () => {
      document.querySelector('[role=dialog]').hidden = true;
      document.getElementById('linked').hidden = false;
    };
    document.getElementById('publish').onclick = () => { window.published += 1; };
    document.querySelector('input[type=file]').onchange = event => {
      window.attempts += 1;
      if (event.target.files[0].name === 'jianxu-12345678901.mp4') {
        document.getElementById('progress').textContent = '上传成功';
      }
    };
    window.choice = (` + watchProduct.toString() + `)();
    true`);
  const point = await run(`(() => {
    const rect = document.getElementById('confirm').getBoundingClientRect();
    return { x: Math.floor(rect.left + 8), y: Math.floor(rect.top + 6) };
  })()`);
  for (const type of ['mouseDown', 'mouseUp']) {
    contents.sendInputEvent({ ...point, type, button: 'left', clickCount: 1 });
  }
  const product = await run('window.choice');
  assert.equal(product?.itemId, '12345678901', JSON.stringify(product));
  const movie = 'a'.repeat(32);
  const draft = { shop: '测试店', revision: 1, checked: true, rights: true, name: product.name,
    itemId: product.itemId, verifiedGroup: product.itemId, fingerprint: 'b'.repeat(64),
    title: '商品示例', description: '测试内容' };
  const info = { draft, issues: [], blockers: [], groups: [product.itemId],
    fingerprint: draft.fingerprint, status: '本机初检通过' };
  const context = {
    movie, product, expected: draft, report: message => process.stdout.write(message + '\n'),
    stage: { isDestroyed: () => false, getURL: () => localOrigin + '/guanghe?movie=' + movie },
    remote: { isDestroyed: () => false, getURL: () => publisher },
    frame: { url: new URL(publisher).searchParams.get('pub_url'), executeJavaScript: run },
  };
  let reservations = 0;
  const deps = {
    fetch: async url => url.endsWith('/video') ?
      new Response('test', { headers: { 'content-length': '4', 'content-type': 'video/mp4' } }) : Response.json(info),
    reserve: async () => { reservations += 1; },
  };
  await run("document.querySelector('[placeholder]').value='保留原文'");
  assert.match((await prepareUpload(context, deps)).error, /已有内容/);
  assert.equal(reservations, 0);
  await run("document.querySelector('[placeholder]').value=''");
  const initial = await prepareUpload(context, deps);
  assert.ok(initial.message, initial.error);
  assert.equal(reservations, 1);
  assert.deepEqual(await run(`[window.attempts,window.published,document.querySelector('[placeholder]').value,
    document.querySelector('[contenteditable]').innerText]`), [1, 0, draft.title, draft.description]);
  // Simulate a new test form in the isolated fixture.
  await run(`
    delete document.documentElement.dataset.jxReady;
    delete document.documentElement.dataset.jxUpload;
    document.querySelector('input[type=file]').value = '';
    document.getElementById('progress').textContent = '';
    document.querySelector('[placeholder]').value = '';
    document.querySelector('[contenteditable]').textContent = '';
    document.querySelector('[contenteditable]').addEventListener('input', event => {
      event.target.textContent = '不同内容';
    }, { once: true });
    true`);
  const mismatch = await prepareUpload(context, deps);
  assert.match(mismatch.error, /正文.*禁止重传/);
  assert.equal(await run('Boolean(document.documentElement.dataset.jxReady)'), false);
  assert.match((await prepareUpload(context, deps)).error, /正文/);
  assert.equal(await run("document.querySelector('[contenteditable]').innerText"), '不同内容');
  await run("document.querySelector('[contenteditable]').textContent='测试内容'");
  info.fingerprint = draft.fingerprint = 'c'.repeat(64);
  assert.match((await prepareUpload(context, deps)).error, /其他版本/);
  info.fingerprint = draft.fingerprint = 'b'.repeat(64);
  const result = await prepareUpload(context, deps);
  assert.match(result.message, /已复核/);
  assert.equal(await run('document.documentElement.dataset.jxReady'), product.itemId);
  assert.equal(reservations, 2);
  const actual = await run(`[window.attempts,window.published,document.querySelector('[placeholder]').value,
    document.querySelector('[contenteditable]').innerText]`);
  assert.deepEqual(actual, [2, 0, draft.title, draft.description]);
  // Guanghe uses a transient textarea separate from the rendered text and counter.
  await run(`
    delete document.documentElement.dataset.jxReady;
    delete document.documentElement.dataset.jxUpload;
    document.querySelector('input[type=file]').value = '';
    document.getElementById('progress').textContent = '';
    document.querySelector('[contenteditable]').remove();
    document.querySelector('[placeholder]').outerHTML =
      '<section><input placeholder="加个标题"><div><span id="display"></span>' +
      '<div>品牌标签 内容标签 <span id="count">0/1000</span></div></div></section><textarea></textarea>';
    document.querySelector('textarea').addEventListener('input', event => {
      document.getElementById('display').textContent = event.target.value;
      document.getElementById('count').textContent = event.target.value.length + '/1000';
      event.target.value = '';
    });
    true`);
  const rendered = await prepareUpload(context, deps);
  assert.ok(rendered.message, rendered.error);
  assert.deepEqual(await run(`[window.attempts,window.published,document.querySelector('textarea').value,
    document.getElementById('display').innerText, document.getElementById('count').innerText]`),
  [3, 0, '', draft.description, '4/1000']);
  await run(`delete document.documentElement.dataset.jxReady;
    document.getElementById('display').textContent = '同长错文'`);
  assert.match((await prepareUpload(context, deps)).error, /正文/);
  await run(`document.getElementById('display').textContent = '测试内容';
    document.getElementById('count').textContent = '5/1000'`);
  assert.match((await prepareUpload(context, deps)).error, /正文/);
  assert.equal(await run('Boolean(document.documentElement.dataset.jxReady)'), false);
  assert.equal(reservations, 3);
  assert.deepEqual(await run('[window.attempts,window.published]'), [3, 0]);
  process.stdout.write('PASS · one mock upload per form, both fields verified, no resend, zero publishes\n');
  app.exit(0);
}).catch(error => {
  process.stderr.write(String(error.stack) + '\n');
  app.exit(1);
});
