'use strict';

// Only copied into the isolated test installation, never shipped.
const { app, BrowserWindow, dialog, Tray } = require('electron');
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
let windowCount = 0;
app.on('browser-window-created', (_, win) => {
  windowCount += 1;
  assert.equal(windowCount, 1, 'Local navigation opened another window');
  let visible = false;
  win.show = () => { visible = true; };
  win.focus = () => {};
  win.webContents.once('did-finish-load', async () => {
    record('version ' + app.getVersion() + ' origin ' + win.webContents.getURL());
    const view = win.webContents;
    const waitFor = async condition => {
      for (let i = 0; i < 150; i += 1) {
        if (!view.isLoadingMainFrame() && await view.executeJavaScript(condition)) {
          return;
        }
        await wait(100);
      }
      assert.fail('Page not ready: ' + condition);
    };
    const checkWorkspace = async () => {
      assert.deepEqual(BrowserWindow.getAllWindows().map(item => item.id), [win.id]);
      assert.ok(await view.executeJavaScript(`typeof require === 'undefined' && typeof process === 'undefined' &&
        !window.jianxuBrowser && (!window.jianxuWorks || Object.keys(window.jianxuWorks).join() === 'onStatus')`));
      assert.ok(win.contentView.children.every(child => !child.getVisible()));
    };
    const labels = menu.items.map(item => item.label);
    record(labels.join(' / '));
    assert.ok(labels.includes('素材库') && labels.includes('上架与审核'));
    const update = menu.items.find(item => item.label.startsWith('检查更新'));
    assert.ok(update);
    assert.ok(await win.webContents.executeJavaScript("!!document.getElementById('browseSources')"));
    assert.ok(labels.includes('镜头检索'));
    assert.ok(labels.includes('成片库'));
    await view.executeJavaScript("document.getElementById('filmShelf').click()");
    await waitFor("location.hash === '#films' && !!document.getElementById('filmsPage')?.shadowRoot?.querySelector('#stats button')");
    await checkWorkspace();
    const stats = await view.executeJavaScript(`(() => {
      const root = document.getElementById('filmsPage').shadowRoot;
      root.querySelector('[data-view=history]').click();
      return [root.querySelectorAll('#products option').length,
        root.querySelectorAll('#rows details').length, root.querySelectorAll('#topicRows h2').length];
    })()`);
    assert.ok(stats[0] > 0 && stats[1] > 0 && stats[2] > 0, JSON.stringify(stats));
    record('FILMS PASS ' + stats.join('/'));
    menu.items.find(item => item.label === '镜头检索').click();
    await waitFor("location.hash === '#shots' && !!document.getElementById('shotsPage')?.shadowRoot?.getElementById('filters')");
    await checkWorkspace();
    record('SHOTS PASS');
    await view.executeJavaScript("document.getElementById('filmShelf').click()");
    await waitFor("location.hash === '#films' && document.getElementById('filmsPage')?.shadowRoot?.getElementById('history')?.hidden === false");
    await checkWorkspace();
    record('SINGLE WINDOW PASS');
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
