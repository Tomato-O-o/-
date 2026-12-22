'use strict';

// Only the product assistant's own persistent partition can opt into session restore.
// No renderer IPC, exports or cross-profile imports. Persistent cookies stay in Chromium.
const { safeStorage } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const { randomUUID } = require('node:crypto');

const partition = 'persist:jianxu-guanghe-v1';
const lifetime = 7 * 24 * 60 * 60 * 1000;
const allowed = new Set(['taobao.com', 'www.taobao.com', 'creator.guanghe.taobao.com',
  'guanghe.taobao.com', 'tmall.com', 'www.tmall.com']);

function scoped(cookie) {
  return cookie.session === true && typeof cookie.domain === 'string' &&
    allowed.has(cookie.domain.replace(/^\./, '')) && cookie.path?.startsWith('/') &&
    !cookie.partitionKey && !cookie.partitioned;
}

function key(cookie) {
  return JSON.stringify([cookie.domain, cookie.path, cookie.name]);
}

async function shopProfile(store) {
  const home = store.storagePath;
  if (!home || path.basename(home) !== partition.slice(8) || !await safeStorage.isAsyncEncryptionAvailable()) {
    throw new Error('本机安全存储不可用');
  }
  const file = path.join(home, 'shop-session.v1');
  const forget = () => fs.rmSync(file, { force: true });
  let confirmed = false;
  let revision = 0;
  let deadline = Date.now() + lifetime;
  let restored = false;
  if (fs.existsSync(file)) {
    try {
      if (fs.statSync(file).size > 2097152) {
        throw new Error('会话数据无效');
      }
      const sealed = fs.readFileSync(file);
      const decoded = await safeStorage.decryptStringAsync(sealed);
      const state = JSON.parse(decoded.result);
      if (state.partition === partition && state.home === home && state.until > Date.now() &&
          state.until <= deadline && Array.isArray(state.entries) && state.entries.every(scoped)) {
        deadline = state.until;
        const existing = new Set((await store.cookies.get({})).map(key));
        for (const cookie of state.entries) {
          if (existing.has(key(cookie))) {
            continue;
          }
          const host = cookie.domain.replace(/^\./, '');
          const options = {
            url: 'https://' + host + '/', path: cookie.path, name: cookie.name,
            value: cookie.value, secure: cookie.secure, httpOnly: cookie.httpOnly, sameSite: cookie.sameSite,
          };
          if (!cookie.hostOnly) {
            options.domain = cookie.domain;
          }
          await store.cookies.set(options);
          restored = true;
        }
      } else {
        forget();
      }
    } catch {
      forget();
      throw new Error('无法恢复上次店铺会话');
    }
  }

  const clear = () => {
    revision += 1;
    confirmed = false;
    restored = false;
    deadline = Date.now() + lifetime;
    forget();
  };
  const onChange = (_event, cookie, cause, removed) => {
    if (removed && scoped(cookie) && cause !== 'overwrite') {
      revision += 1;
      forget();
    }
  };
  store.cookies.on('changed', onChange);
  const observe = value => {
    if (!URL.canParse(value)) {
      return;
    }
    const url = new URL(value);
    if (url.protocol !== 'https:') {
      return;
    }
    if (['login.taobao.com', 'passport.taobao.com', 'login.tmall.com'].includes(url.hostname) ||
        (allowed.has(url.hostname) && /\/(?:logout|loginout|signout)(?:[./]|$)/i.test(url.pathname))) {
      clear();
    } else if (url.hostname === 'creator.guanghe.taobao.com' && url.pathname.startsWith('/page/')) {
      confirmed = true;
    }
  };
  const save = async () => {
    if (!confirmed) {
      return;
    }
    const current = revision;
    const entries = (await store.cookies.get({ session: true })).filter(scoped);
    if (current !== revision || !confirmed) {
      return;
    }
    if (!entries.length || deadline <= Date.now()) {
      forget();
      return;
    }
    const content = await safeStorage.encryptStringAsync(JSON.stringify({ partition, home, until: deadline, entries }));
    if (current !== revision || !confirmed) {
      return;
    }
    const next = file + '.' + randomUUID();
    try {
      fs.writeFileSync(next, content, { flag: 'wx', mode: 0o600 });
      fs.renameSync(next, file);
    } finally {
      fs.rmSync(next, { force: true });
    }
  };
  return { observe, clear, save, restored, dispose: () => store.cookies.removeListener('changed', onChange) };
}

module.exports = { shopProfile, partition };
