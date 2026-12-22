'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { worksUrl, isWorks } = require('./works.cjs');
const { watchWorks } = require('./watch-works.cjs');

const runtime = path.join(require('./paths.cjs').root, '.runtime');

function needsCheck(history, proofs, now) {
  if (history.some(({ platform }) => platform?.state === '审核中' &&
      typeof platform.listing?.videoId === 'string' && /^[1-9]\d{5,18}$/.test(platform.listing.videoId))) {
    return true;
  }
  // A receipt only prompts a read. syncWorks independently verifies any new binding.
  return proofs.some(proof => /^[a-f0-9]{32}$/.test(proof.movie) && Number.isFinite(proof.verified) &&
    proof.verified <= now && now - proof.verified <= 3600000 &&
    history.some(row => row.platform?.revision === 0 && row.file.endsWith('-' + proof.movie + '.mp4')));
}

async function hasPending(origin) {
  const response = await fetch(origin + '/history', { redirect: 'error', signal: AbortSignal.timeout(8000) });
  if (!response.ok) {
    throw new Error('读取审核台账失败');
  }
  const history = await response.json();
  if (needsCheck(history, [], Date.now())) {
    return true;
  }
  let files;
  try {
    files = await fs.readdir(runtime);
  } catch (error) {
    if (error.code === 'ENOENT') {
      return false;
    }
    throw error;
  }
  for (const name of files.filter(value => /^work-ready-[a-f0-9]{64}\.json$/.test(value))) {
    const proof = JSON.parse(await fs.readFile(path.join(runtime, name), 'utf8'));
    if (needsCheck(history, [proof], Date.now())) {
      return true;
    }
  }
  return false;
}

// The off-screen reader shares the store session, never the operator's form or search box.
function readRound({ create, origin, report }) {
  return new Promise(resolve => {
    const view = create();
    const remote = view.webContents;
    let finished = false;
    const finish = ok => {
      if (finished) {
        return;
      }
      finished = true;
      clearTimeout(timer);
      if (!view.isDestroyed()) {
        view.destroy();
      }
      resolve(ok);
    };
    const timer = setTimeout(() => {
      report('光合查询超时，保留已有审核结果。');
      finish(false);
    }, 90000);
    remote.once('destroyed', () => finish(false));
    remote.once('did-finish-load', () => {
      if (!isWorks(remote.getURL())) {
        report('自动同步未进入作品管理，请核对店铺登录。');
        finish(false);
      }
    });
    watchWorks(remote, origin, () => !finished, message => {
      if (!finished) {
        timer.refresh();
        report(message);
      }
    }, true, finish);
    view.loadURL(worksUrl).catch(() => {
      if (!finished) {
        report('暂时无法读取光合作品，保留已有审核结果。');
        finish(false);
      }
    });
  });
}

function startMonitor(options, pending = hasPending, read = readRound) {
  let stopped = false;
  let failures = 0;
  let timer;
  async function check() {
    try {
      const needed = await pending(options.origin);
      if (stopped) {
        return;
      }
      if (!needed || await read(options)) {
        failures = 0;
      } else {
        failures += 1;
      }
    } catch {
      failures += 1;
      options.report('自动同步未完成，请检查本机台账和光合登录。');
    }
    if (!stopped) {
      if (failures >= 3) {
        options.report('自动同步连续失败 3 次，已暂停。打开“同步光合作品”可重新核对。');
        return;
      }
      timer = setTimeout(check, 60000 * (2 ** failures));
    }
  }
  if (options.delayFirst) {
    timer = setTimeout(check, 60000);
  } else {
    void check();
  }
  const stop = () => {
    stopped = true;
    clearTimeout(timer);
  };
  stop.paused = () => failures >= 3;
  return stop;
}

module.exports = { startMonitor, needsCheck, hasPending, readRound };
