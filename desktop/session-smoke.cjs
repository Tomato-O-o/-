'use strict';

// Run with Electron. This fixture never opens the live profile or a Taobao URL.
const { app, BrowserWindow, session } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { keepSession, flushSession } = require('./keep-session.cjs');

const reopen = process.argv.includes('--verify-restart');
const testName = process.argv.find(value => /^jianxu-profile-test-[a-f0-9]{24}$/.test(value));
const profile = testName ? path.join(os.tmpdir(), testName) : fs.mkdtempSync(path.join(os.tmpdir(), 'jianxu-profile-test-'));
app.setPath('userData', profile);
app.whenReady().then(async () => {
  const store = session.fromPartition('persist:isolated-test');
  const url = 'https://example.invalid/';
  if (reopen) {
    const result = await store.cookies.get({ url });
    assert.ok(result.some(item => item.name === 'durable' && !item.session));
    assert.ok(!result.some(item => item.name === 'fixture'));
    console.log('PASS persisted browser data after full restart, session-only data expired');
    app.quit();
    return;
  }
  const win = new BrowserWindow({
    show: false, focusable: false, skipTaskbar: true, opacity: 0,
    webPreferences: { session: store, sandbox: true },
  });
  const warnings = [];
  const notify = text => warnings.push(text);
  const handle = keepSession(win, store, notify, () => false);
  assert.ok(handle.hasTray);
  await win.loadURL('data:text/html,<title>fixture</title>');
  await store.cookies.set({ url, name: 'durable', value: 'test', expirationDate: Date.now() / 1000 + 600 });
  await store.cookies.set({ url, name: 'fixture', value: 'example' });
  const page = win.webContents.id;
  assert.equal(await handle.save(), true);
  win.showInactive();
  assert.ok(win.isVisible());
  win.close();
  assert.ok(!win.isDestroyed() && !win.isVisible());
  app.emit('second-instance', {}, ['--product-assist', '--shop-works']);
  assert.equal(win.isVisible(), false);
  app.emit('second-instance');
  assert.ok(win.isVisible());
  assert.equal(win.webContents.id, page);
  const cookies = await store.cookies.get({ url, name: 'fixture' });
  assert.equal(cookies.length, 1);
  assert.equal(cookies[0].session, true);
  assert.equal(warnings.length, 0);
  assert.equal(await flushSession({ flushStorageData() { throw new Error('fixture'); } }, notify), false);
  assert.equal(warnings.length, 1);
  console.log('PASS close to tray, reopen same page, session-only fixture, flush failure fallback');
  app.quit();
}).catch(error => {
  console.error(error.message);
  app.exit(1);
});
