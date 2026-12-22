'use strict';

// Two isolated windows on loopback. No store session, publication or production writes.
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const http = require('node:http');
const assert = require('node:assert/strict');
const { setTimeout: wait } = require('node:timers/promises');
const { guardForm } = require('./form.cjs');
const { watchProduct, prepareUpload, confirmProduct } = require('./autofill.cjs');
const { matchMovies } = require('./matches.cjs');
const { publisher, localOrigin } = require('./policy.cjs');

app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'jianxu-continuous-')));
const log = data => process.stdout.write(JSON.stringify({ time: new Date().toISOString(), ...data }) + '\n');
const cases = [
  ['1107018093089', '陈皮瓜子', 'ca485695339b4b87816508894d719507'],
  ['1107043393182', '葱油拌面酱', '6db4fdc290f946d4966dfdd7deaf3349'],
];
const data = new Map();
const entries = [];
const rows = [];
for (const [index, [itemId, name, movie]] of cases.entries()) {
  const file = fs.readdirSync(path.join(__dirname, '../output')).find(value => value.endsWith(movie + '.mp4'));
  const draft = { name, itemId, shop: '隔离测试', checked: true, rights: true, revision: 1, verifiedGroup: itemId,
    fingerprint: movie.repeat(2), title: name + '实拍', description: '一起看看实物细节。 #' + name + ' #实物展示',
    channel: '逛逛', declaration: '待确认', url: itemId };
  const detail = { file, draft, fillOffer: { ...draft, preview: true }, formEligible: true, importAuthorized: true,
    issues: ['画质提示'], blockers: ['画质提示'], groups: [itemId], originals: [], warnings: [], lines: [],
    status: '仅供预览', fingerprint: draft.fingerprint };
  for (const [key, score, state] of [[movie, 92 - index, '未送审'], ['f'.repeat(31) + index, 99, '审核中'],
    ...(index ? [] : [['e'.repeat(32), 77, '未送审']])]) {
    data.set(key, detail);
    entries.push({ file: '成片-' + key + '.mp4', platform: { state }, quality: { score }, sources: [{ sku: itemId }] });
    rows.push({ key, draft, goal: name });
  }
}
const web = file => fs.readFileSync(path.join(__dirname, '../web', file), 'utf8');
const mock = '<script>window.jianxuBrowser={onStatus(){},onShop(){},async action(op,arg){' +
  'return (await fetch("/action",{method:"POST",body:JSON.stringify({op,arg})})).json()}};' +
  'window.nextClicks=0;document.addEventListener("click",e=>{if(e.target.id==="assistNext")nextClicks++})</script>';
const rightPage = '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'">' +
  '<div role="dialog"><div role="tab" aria-selected="true">本店商品</div><input role="searchbox">' +
  '<div><input type="checkbox" checked><img width="22" height="22"><a>商品</a></div><button>确定</button></div>' +
  '<section hidden><label>关联商品</label><img width="25" height="25"><span>1/6</span></section>' +
  '<input type="file" accept="video/mp4"><p id="progress"></p><input placeholder="加个标题">' +
  '<div contenteditable="true"></div><button id="publish">立即发布</button>';
app.whenReady().then(async () => {
  const makeWindow = () => new BrowserWindow({ show: false, width: 1500, height: 900, webPreferences: {
    sandbox: true, backgroundThrottling: false, contextIsolation: true, nodeIntegration: false,
  } });
  const stage = makeWindow();
  const form = makeWindow();
  const left = js => stage.webContents.executeJavaScript(js, true);
  const right = js => form.webContents.executeJavaScript(js, true);
  await form.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(rightPage));
  await right('(' + guardForm.toString() + ')("",true)');
  await right('(' + watchProduct.toString() + ')("install")');
  await right("window.sent=[];window.posts=0;document.querySelector('button').onclick=()=>{" +
    "document.querySelector('[role=dialog]').hidden=true;document.querySelector('section').hidden=false;};" +
    "document.getElementById('publish').onclick=()=>posts++;document.querySelector('[type=file]').onchange=e=>{" +
    "sent.push(e.target.files[0].size);document.getElementById('progress').textContent='上传成功'};true");
  let token = 0;
  let selected;
  let origin;
  const action = async ({ op, arg }) => {
    if (op === 'session-info') return { assist: true, picker: true, generatedFill: true };
    if (op === 'watch-product') {
      const product = await right('(' + watchProduct.toString() + ')("take")');
      if (!product || arg.filledItemId === product.itemId) return {};
      assert.ok((await right('(' + confirmProduct.toString() + ')(' + JSON.stringify(product) + ')')).ok);
      const matches = await matchMovies(origin, product);
      selected = { token: ++token, matches, product };
      log({ event: 'watch-product', previous: arg.filledItemId, current: product.itemId, scores: matches.map(m => m.score) });
      return { ...product, token, matches };
    }
    if (op !== 'fill-product') return {};
    const { product, matches } = selected;
    assert.equal(arg.token, selected.token);
    assert.equal(arg.movie, matches[0].key);
    const detail = data.get(arg.movie);
    const file = fs.readFileSync(path.join(__dirname, '../output', detail.file));
    const context = {
      movie: arg.movie, product, expected: { ...detail.draft, form: matches[0].form }, report: () => {},
      stage: { isDestroyed: () => false, getURL: () => localOrigin + '/guanghe' + new URL(stage.webContents.getURL()).search },
      remote: { isDestroyed: () => false, getURL: () => publisher },
      frame: { url: new URL(publisher).searchParams.get('pub_url'), executeJavaScript: right },
    };
    const reply = await prepareUpload(context, { reserve: async () => {}, fetch: async url => url.endsWith('/video') ?
      new Response(file, { headers: { 'content-length': String(file.length), 'content-type': 'video/mp4' } }) :
      Response.json(detail) });
    assert.ok(reply.message, reply.error);
    const fields = await right("[document.querySelector('[placeholder]').value,document.querySelector('[contenteditable]').innerText]");
    assert.deepEqual(fields, [detail.draft.title, detail.draft.description]);
    log({ event: 'fill-product', itemId: product.itemId, movie: arg.movie, bytes: file.length, fields });
    return reply;
  };
  const server = http.createServer(async (req, res) => {
    const route = req.url.split('?')[0];
    const json = value => res.end(JSON.stringify(value));
    if (route === '/action') {
      let body = '';
      req.setEncoding('utf8');
      for await (const part of req) body += part;
      try {
        json(await action(JSON.parse(body)));
      } catch (error) {
        process.stderr.write(error.stack + '\n');
        app.exit(1);
      }
    } else if (route === '/guanghe') {
      res.setHeader('Content-Type','text/html;charset=utf-8');
      res.end(web('guanghe.html').replace('<head>', '<head>' + mock));
    } else if (/^\/web\/[\w-]+\.(js|css)$/.test(route)) {
      res.setHeader('Content-Type', route.endsWith('js') ? 'application/javascript' : 'text/css');
      res.end(web(route.slice(5)));
    } else if (route === '/history') json(entries);
    else if (route === '/guanghe/list') json(rows);
    else if (data.has(route.slice(9))) json(data.get(route.slice(9)));
    else res.writeHead(404).end();
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  origin = 'http://127.0.0.1:' + server.address().port;
  await stage.loadURL(origin + '/guanghe');
  log({ mode: 'isolated Electron, local MP4, simulated listings/scores & publisher, no Taobao' });
  for (const [index, [id, name, key]] of cases.entries()) {
    const point = await right("(()=>{document.querySelector('section').hidden=true;" +
      "document.querySelector('[role=dialog]').hidden=false;document.querySelector('[type=file]').value='';" +
      "document.querySelector('[placeholder]').value='';document.querySelector('[contenteditable]').innerText='';" +
      "document.getElementById('progress').textContent='';document.querySelector('a').href='https://item.taobao.com/item.htm?id=" +
      id + "';document.querySelector('a').innerText='" + name + "';" +
      "document.querySelectorAll('img').forEach(i=>i.src='https://example.invalid/" + id + ".jpg');" +
      "const rect=document.querySelector('button').getBoundingClientRect();return {x:Math.floor(rect.left+6),y:Math.floor(rect.top+6)}})()");
    for (const type of ['mouseDown', 'mouseUp']) {
      form.webContents.sendInputEvent({ ...point, type, button: 'left', clickCount: 1 });
    }
    for (let retry = 0; retry < 120; retry += 1) {
      if (await left("el('matchProduct').innerText.includes('" + id + "') && el('matchList').innerText.includes('已填入')")) break;
      await wait(150);
    }
    const state = await left("({product:el('matchProduct').innerText, movie:current, enabled:el('autoUpload').checked," +
      "nextClicks, warning:el('assistState').innerText.includes('画质')})");
    log({ event: 'verified', ...state });
    assert.equal(state.movie, key);
    assert.ok(state.enabled && state.warning && state.product.includes(id));
    assert.equal(state.nextClicks, 0);
    assert.equal(await right('sent.length'), index + 1);
    assert.equal(await right('posts'), 0);
  }
  log({ result: 'PASS', fills: await right('sent.length'), nextClicks: await left('nextClicks'), publishes: await right('posts') });
  app.exit(0);
}).catch(error => { process.stderr.write(error.stack + '\n'); app.exit(1); });
