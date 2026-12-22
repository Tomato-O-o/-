'use strict';

// Only copied into the isolated test installation, never shipped.
const { app, dialog, Tray } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const folder = path.resolve(__dirname, '../..');
assert.ok(folder.includes(path.join('.runtime', 'desktop-release', 'checks')));
app.setPath('appData', path.join(folder, 'probe-data'));
const record = value => fs.appendFileSync(path.join(folder, 'probe.log'), value + '\n');
const fail = error => {
  record('FAIL ' + error);
  app.exit(1);
};
process.on('unhandledRejection', fail);
process.on('uncaughtException', fail);
dialog.showErrorBox = (_, message) => fail(message);
const upgrade = require('./package.json').probeUpgrade;
if (upgrade) {
  const processApi = require('node:child_process');
  const spawn = processApi.spawn;
  processApi.spawn = (file, args, options) => {
    if (!file.endsWith('JianxuSetup.exe')) {
      return spawn(file, args, options);
    }
    assert.deepEqual(args, ['/SILENT', '/NORESTART', '/JXUPDATE=1']);
    record('handoff');
    return spawn(file, ['/VERYSILENT', '/JXPROBE=1', '/NORESTART', '/SUPPRESSMSGBOXES',
      '/DIR=' + folder, '/LOG=' + folder + '-upgrade.log'], { ...options, windowsHide: true });
  };
}
let notice = '';
dialog.showMessageBox = async (_, options) => {
  notice = options.message;
  record(notice);
  return { response: upgrade && notice.includes('→') ? 0 : 1 };
};
app.on('session-created', session => {
  session.webRequest.onBeforeRequest((details, callback) => {
    callback({ cancel: !details.url.startsWith('http://127.0.0.1:') && !details.url.startsWith('data:') });
  });
});
let menu;
const original = Tray.prototype.setContextMenu;
Tray.prototype.setContextMenu = function (provided) {
  menu = provided;
  return original.call(this, menu);
};
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
app.on('browser-window-created', (_, win) => {
  let visible = false;
  win.show = () => { visible = true; };
  win.focus = () => {};
  win.webContents.once('did-finish-load', async () => {
    record('version ' + app.getVersion() + ' origin ' + win.webContents.getURL());
    if (new URL(win.webContents.getURL()).pathname === '/films/') {
      const view = win.webContents;
      assert.ok(await view.executeJavaScript(
        "typeof require === 'undefined' && typeof process === 'undefined' && !window.jianxuBrowser"
      ));
      for (let i = 0; i < 80; i += 1) {
        if (await view.executeJavaScript("document.querySelector('#stats button') !== null")) {
          break;
        }
        await wait(100);
      }
      const stats = await view.executeJavaScript(`(() => {
        document.querySelector('[data-view=history]').click();
        return [document.querySelectorAll('#products option').length,
          document.querySelectorAll('#rows details').length, document.querySelectorAll('#topicRows h2').length];
      })()`);
      assert.ok(stats[0] > 0 && stats[1] > 0 && stats[2] > 0, JSON.stringify(stats));
      record('FILMS PASS ' + stats.join('/'));
      win.close();
      return;
    }
    if (new URL(win.webContents.getURL()).pathname === '/shots/') {
      assert.ok(await win.webContents.executeJavaScript("!!document.getElementById('filters')"));
      assert.ok(await win.webContents.executeJavaScript(
        "typeof require === 'undefined' && typeof process === 'undefined' && !window.jianxuWorks"
      ));
      record('SHOTS PASS');
      win.close();
      return;
    }
    const labels = menu.items.map(item => item.label);
    record(labels.join(' / '));
    assert.ok(labels.includes('素材库') && labels.includes('上架与审核'));
    const update = menu.items.find(item => item.label.startsWith('检查更新'));
    assert.ok(update);
    assert.ok(await win.webContents.executeJavaScript("!!document.getElementById('browseSources')"));
    assert.ok(labels.includes('镜头检索'));
    await win.webContents.executeJavaScript(`document.querySelector('a[href="/shots/"]').click()`);
    for (let i = 0; i < 60 && !fs.readFileSync(path.join(folder, 'probe.log'), 'utf8').includes('SHOTS PASS'); i += 1) {
      await wait(100);
    }
    assert.ok(fs.readFileSync(path.join(folder, 'probe.log'), 'utf8').includes('SHOTS PASS'));
    assert.ok(labels.includes('成片库'));
    await win.webContents.executeJavaScript("document.getElementById('filmShelf').click()");
    for (let i = 0; i < 120 && !fs.readFileSync(path.join(folder, 'probe.log'), 'utf8').includes('FILMS PASS'); i += 1) {
      await wait(100);
    }
    assert.ok(fs.readFileSync(path.join(folder, 'probe.log'), 'utf8').includes('FILMS PASS'));
    win.close();
    await wait(100);
    assert.ok(!win.isDestroyed());
    visible = false;
    if (upgrade) {
      record('PASS');
      update.click();
      return;
    }
    update.click();
    for (let i = 0; i < 30 && !notice; i += 1) {
      await wait(100);
    }
    assert.ok(visible && notice.includes('最新版本'));
    const status = await fetch(require('./policy.cjs').localOrigin + '/desktop-state');
    const data = await status.json();
    assert.equal(data.owner, process.pid);
    assert.equal(data.version, app.getVersion());
    record('PASS');
    app.quit();
  });
});
setTimeout(() => fail('timeout'), 45000);
require('./audit-monitor.cjs').startMonitor = () => () => {};
require('./main.cjs');
