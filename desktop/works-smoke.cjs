'use strict';

// Isolated Electron test, uses only inline HTML. No shop account or real ledger writes.
const { app, BrowserWindow } = require('electron');
const os = require('node:os');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { readWorks, worksUrl } = require('./works.cjs');
const { readRound } = require('./audit-monitor.cjs');
const { searchWork } = require('./watch-works.cjs');

app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'jianxu-works-smoke-')));
app.whenReady().then(async () => {
  const window = new BrowserWindow({ show: false, webPreferences: {
    sandbox: true, contextIsolation: true, nodeIntegration: false, backgroundThrottling: false,
  } });
  const run = code => window.webContents.executeJavaScript(code);
  const html = '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'">' +
    '<input placeholder="请输入作品ID或关键字"><button>搜索</button><button>发布作品</button>' +
    '<table><tr><td><table><tr><td>00:12</td><td>示例标题<br>ID:<span id="work">9820000000000009</span>' +
    ' | 2026-12-21 15:06:24<br>0 0 0 0</td></tr></table></td><td>公域审核中</td><td>操作</td></tr></table>';
  await window.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html));
  await run("window.searches=0;window.posts=0;document.querySelector('button').onclick=()=>{" +
    "window.searches++;document.getElementById('work').textContent=document.querySelector('input').value;};" +
    "document.querySelectorAll('button')[1].onclick=()=>window.posts++;true");
  const rows = () => run('(' + readWorks.toString() + ')()');
  const search = (id, previous) => run('(' + searchWork.toString() + ')(...' + JSON.stringify([id, previous]) + ')');
  assert.deepEqual(await rows(), [{ id: '9820000000000009', title: '示例标题', time: '2026-12-21 15:06:24',
    seconds: 12, label: '公域审核中', online: '' }]);
  assert.equal(await search('9820000000000008', ''), true);
  assert.equal((await rows())[0].id, '9820000000000008');
  assert.equal(await search('9820000000000007', ''), false);
  assert.equal(await search('9820000000000007', '9820000000000008'), true);
  assert.equal(await search('invalid', '9820000000000007'), false);
  await run("document.querySelector('input').value='自行搜索'");
  assert.equal(await search('9820000000000006', '9820000000000007'), false);
  assert.deepEqual(await run("[window.searches,window.posts,document.querySelector('input').value]"), [2, 0, '自行搜索']);
  process.stdout.write('PASS · nested cells, 2 exact queries, user input preserved, 0 publishes\n');
  const id = '9820000000000008';
  const item = { file: '成片-20261221-110847-' + 'a'.repeat(32) + '.mp4',
    platform: { state: '审核中', revision: 1, listing: { videoId: id, status: '待核对' } } };
  let writes = 0;
  let searches = 0;
  const origin = 'http://fixture.invalid';
  global.fetch = async (url, options) => {
    if (url === origin + '/history') {
      return Response.json([item]);
    }
    if (url === origin + '/guanghe/list') {
      return Response.json([]);
    }
    assert.equal(url, origin + '/history/' + 'a'.repeat(32) + '/review');
    assert.equal(options.method, 'POST');
    const payload = JSON.parse(options.body);
    assert.equal(payload.listing.videoId, id);
    assert.equal(payload.revision, item.platform.revision);
    writes += 1;
    item.platform = { ...payload, revision: payload.revision + 1 };
    return Response.json(item.platform);
  };
  for (const label of ['公域审核中', '公域审核通过']) {
    const create = () => {
      const reader = new BrowserWindow({ show: false, webPreferences: { sandbox: true, backgroundThrottling: false } });
      const remote = reader.webContents;
      const script = 'document.querySelector("button").onclick = () => {' +
        'document.getElementById("work").textContent = document.querySelector("input").value;' +
        'document.querySelector("table").rows[0].cells[1].textContent=' + JSON.stringify(label) + ';};true';
      return {
        webContents: {
          getURL: () => worksUrl,
          on: remote.on.bind(remote), once: remote.once.bind(remote),
          isDestroyed: () => remote.isDestroyed(),
          executeJavaScript: code => {
            if (code.startsWith('(async function searchWork')) {
              searches += 1;
            }
            return remote.executeJavaScript(code);
          },
        },
        isDestroyed: () => reader.isDestroyed(), destroy: () => reader.destroy(),
        loadURL: async url => {
          assert.equal(url, worksUrl);
          await reader.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html));
          await remote.executeJavaScript(script);
        },
      };
    };
    const reports = [];
    assert.equal(await readRound({ origin, create, report: message => reports.push(message) }), true, reports.join(' '));
    assert.equal(item.platform.state, label === '公域审核中' ? '审核中' : '通过');
  }
  assert.equal(writes, 1);
  assert.equal(searches, 2);
  assert.equal(item.platform.listing.status, '待核对');
  process.stdout.write('PASS · hidden background reader, two new ID queries, one approval, no invented listing\n');
  app.exit(0);
}).catch(error => {
  process.stderr.write(String(error.stack) + '\n');
  app.exit(1);
});
