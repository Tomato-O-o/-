'use strict';

// Synthetic cookies in a new temporary test profile, no site visits.
const { app, session } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { shopProfile, partition } = require('./shop-profile.cjs');

const test = process.argv.find(value => /^jx-profile-check-[a-f0-9]{32}$/.test(value));
assert.ok(test);
const root = path.join(os.tmpdir(), test);
const phase = process.argv.at(-1);
if (phase === 'first') {
  fs.mkdirSync(root);
}
app.setPath('userData', root);
app.whenReady().then(async () => {
  const store = session.fromPartition(partition);
  assert.ok(store.storagePath.startsWith(root + path.sep));
  const state = await shopProfile(store);
  const url = 'https://creator.guanghe.taobao.com/page/workspace/tb';
  const file = path.join(store.storagePath, 'shop-session.v1');
  const fixture = { url, name: 'synthetic', value: 'synthetic-only-for-test', httpOnly: true,
    secure: true, sameSite: 'lax', path: '/page', domain: '.taobao.com' };
  if (phase === 'first') {
    await store.cookies.set(fixture);
    await store.cookies.set({ ...fixture, name: 'persistent', expirationDate: Date.now() / 1000 + 300 });
    await store.cookies.set({ url: 'https://example.invalid/', name: 'ignored', value: 'ignore' });
    state.observe(url);
    await state.save();
    await store.cookies.flushStore();
    assert.ok(!fs.readFileSync(file).includes(fixture.value));
  } else if (phase === 'second') {
    assert.ok(state.restored);
    const list = await store.cookies.get({ url });
    assert.ok(list.some(x => x.name === fixture.name && x.session && x.secure && x.httpOnly &&
      x.path === fixture.path && x.value === fixture.value && x.sameSite === 'lax' && !x.hostOnly));
    assert.ok(list.some(x => x.name === 'persistent' && !x.session));
    assert.equal((await store.cookies.get({ name: 'ignored' })).length, 0);
    state.observe('https://login.taobao.com/member/login.jhtml');
    await state.save();
    assert.ok(!fs.existsSync(file));
  } else {
    assert.equal(state.restored, false);
    assert.equal((await store.cookies.get({ name: fixture.name })).length, 0);
    assert.equal((await store.cookies.get({ name: 'persistent' })).length, 1);
  }
  state.dispose();
  console.log('PASS ' + phase);
  app.quit();
}).catch(error => {
  console.error(error.message);
  app.exit(1);
});
