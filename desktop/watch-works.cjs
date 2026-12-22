'use strict';

const { isWorks, readWorks, syncWorks } = require('./works.cjs');

// Only used in the dedicated audit window. Never replace a user's own query.
async function searchWork(id, previous, keyword = false) {
  const visible = node => node.getClientRects().length > 0;
  const inputs = [...document.querySelectorAll('input')].filter(node =>
    visible(node) && node.placeholder?.replace(/\s/g, '') === '请输入作品ID或关键字');
  const buttons = [...document.querySelectorAll('button,[role=button]')].filter(node =>
    visible(node) && node.innerText.trim() === '搜索');
  const input = inputs[0];
  const button = buttons[0];
  const valid = keyword ? /^[\p{L}\d]{2,20}$/u.test(id) && !/^\d+$/.test(id) : /^[1-9]\d{5,18}$/.test(id);
  if (!valid || inputs.length !== 1 || buttons.length !== 1 ||
      input.value !== previous || input.disabled || input.readOnly || button.disabled ||
      document.activeElement === input) {
    return false;
  }
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, id);
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await new Promise(resolve => setTimeout(resolve, 200));
  if (input.value !== id || !visible(input) || !visible(button) || button.disabled ||
      document.activeElement === input || button.innerText.trim() !== '搜索') {
    return false;
  }
  button.click();
  return true;
}

// Observe two equal snapshots before syncing. Do not rewrite an unchanged page.
function watchWorks(remote, origin, visible, report, lookup = false, complete = () => {}) {
  let epoch = 0;
  let busy = false;
  let last = '';
  let previous = '';
  let empty = 0;
  let pending;
  let manual = false;
  let query = '';
  let deadline = 0;
  let hits = 0;
  let updates = 0;
  let problems = 0;
  let missed = 0;
  const reset = (_event, _url, _same, main) => {
    if (main === false || _event?.isMainFrame === false) {
      return;
    }
    epoch += 1;
    last = '';
    previous = '';
    empty = 0;
    pending = undefined;
    manual = false;
    query = '';
    deadline = 0;
    hits = 0;
    updates = 0;
    problems = 0;
    missed = 0;
  };
  const onInput = () => {
    complete(false);
    manual = true;
    pending = [];
    query = '';
    deadline = 0;
  };
  async function requestNext(current) {
    const next = pending.shift();
    const keyword = !/^\d+$/.test(next);
    report('正在查询光合作品 ' + next + '，已匹配 ' + hits + ' 条');
    const ok = await remote.executeJavaScript('(' + searchWork.toString() + ')(' + JSON.stringify(next) +
      ',' + JSON.stringify(query) + ',' + keyword + ')');
    if (!current() || manual) {
      return;
    }
    if (!ok) {
      report('自动查询已暂停，请在光合按作品 ID 查询 ' + next);
      onInput();
      return;
    }
    query = next;
    deadline = Date.now() + 15000;
    // A new search may return exactly the same row, including its pending label.
    previous = '';
    last = '';
  }
  async function scan() {
    if (busy || remote.isDestroyed() || !visible() || !isWorks(remote.getURL())) {
      return;
    }
    busy = true;
    const version = epoch;
    const current = () => !remote.isDestroyed() && version === epoch && visible() && isWorks(remote.getURL());
    try {
      const rows = await remote.executeJavaScript('(' + readWorks.toString() + ')()');
      if (!current()) {
        return;
      }
      const byId = /^\d+$/.test(query);
      if (deadline && !rows?.some(row => byId ? row.id === query : row.title.includes(query))) {
        if (Date.now() > deadline) {
          if (byId) {
            missed += 1;
            problems += 1;
          }
          report('未查到作品 ' + query + '，请核对店铺和搜索条件。原记录保留。');
          if (pending.length) {
            await requestNext(current);
          } else if (byId) {
            onInput();
          } else {
            deadline = 0;
            complete(missed === 0);
          }
        }
        return;
      }
      if (!Array.isArray(rows) || !rows.length) {
        previous = '';
        last = '';
        empty += 1;
        if (empty === 5) {
          report('当前页没有可识别的作品，请核对店铺、日期或搜索条件。');
          complete(false);
        }
        return;
      }
      empty = 0;
      const signature = JSON.stringify(rows);
      if (previous !== signature) {
        previous = signature;
        return;
      }
      if (signature === last) {
        return;
      }
      last = signature;
      const result = await syncWorks(origin, rows, current);
      if (!current()) {
        return;
      }
      deadline = 0;
      const message = '光合本页 ' + rows.length + ' 条，匹配 ' + result.matched + ' 条，更新 ' + result.saved +
        ' 条，待核对 ' + result.ambiguous + ' 条' + (result.failed ? '，未确认 ' + result.failed + ' 条，请刷新核对' : '');
      if (!lookup || manual) {
        report(message);
        return;
      }
      if (!pending) {
        pending = [...result.missing, ...(result.keywords || [])];
      }
      hits += result.matched;
      updates += result.saved;
      problems += result.ambiguous + result.failed;
      if (result.failed) {
        report(message);
        onInput();
        return;
      }
      if (!pending.length) {
        const summary = query ? '本次匹配 ' + hits + ' 条，更新 ' + updates + ' 条，需核对 ' + problems + ' 条' : message;
        report(summary);
        complete(missed === 0);
        return;
      }
      await requestNext(current);
    } catch {
      if (current()) {
        onInput();
        report('未完成同步，请检查本机服务与光合作品页。');
      }
    } finally {
      busy = false;
    }
  }
  remote.on('did-start-navigation', reset);
  if (lookup) {
    remote.on('before-input-event', onInput);
    remote.on('before-mouse-event', (_event, input) => {
      if (input.type === 'mouseDown' && isWorks(remote.getURL())) {
        onInput();
      }
    });
  }
  const timer = setInterval(scan, 1800);
  remote.once('destroyed', () => clearInterval(timer));
  return reset;
}

module.exports = { watchWorks, searchWork };
