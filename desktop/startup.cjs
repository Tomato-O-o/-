'use strict';

const { appendFileSync, statSync, writeFileSync } = require('node:fs');
const { setTimeout: delay } = require('node:timers/promises');

function startupLog(file, version, event) {
  // Only codes, versions and timing. Never persist backend output or shop data.
  const line = new Date().toISOString() + ' ' + version + ' ' + event + '\n';
  try {
    if (statSync(file, { throwIfNoEntry: false })?.size > 128 * 1024) {
      writeFileSync(file, line);
    } else {
      appendFileSync(file, line);
    }
    return true;
  } catch {
    return false;
  }
}

function failureCode(error) {
  const value = String(error?.code || error?.name || 'unknown');
  return /^[A-Za-z0-9_]{1,48}$/.test(value) ? value : 'unknown';
}

function diagnostic(chunk) {
  const text = String(chunk);
  const missing = text.match(/ModuleNotFoundError: No module named '([A-Za-z0-9_.]{1,100})'/);
  if (missing) {
    return 'missing-module ' + missing[1];
  }
  if (/10048|10013|error while attempting to bind/i.test(text)) {
    return 'port-unavailable';
  }
  if (text.includes('剪序服务仍在运行')) {
    return 'service-lock';
  }
  const error = text.match(/(?:^|\n)([A-Za-z]{1,40}(?:Error|Exception)):/);
  return error?.[1] || '';
}

class StartFailure extends Error {}

// Do not launch a second worker while the first process is still starting.
// A prior service can briefly outlive its desktop during an upgrade.
async function ensureService({ probe, launch, record, wait = delay, now = Date.now }) {
  const start = now();
  let attempts = 0;
  let running = false;
  let reason = '';
  let status = '';
  let tail = '';
  let retryAt = start;
  const log = event => record(event + ' ' + (now() - start) + 'ms');
  const stopped = code => {
    running = false;
    reason = diagnostic(tail) || code;
    log('stopped ' + code + ' ' + reason);
    retryAt = now() + attempts * 900;
  };
  while (now() - start < 35000) {
    status = await probe();
    if (status === 'owned') {
      log('ready');
      return;
    }
    if (status === 'other') {
      if (now() - start >= 12000) {
        break;
      }
    } else if (!running && now() >= retryAt) {
      if (attempts >= 3) {
        break;
      }
      attempts += 1;
      tail = '';
      reason = '';
      running = true;
      log('launch ' + attempts);
      try {
        const child = launch();
        child.stderr?.setEncoding('utf8');
        child.stderr?.on('error', error => log('stderr-error ' + failureCode(error)));
        child.stderr?.on('data', chunk => {
          tail = (tail + chunk).slice(-4096);
        });
        child.once('error', error => {
          log('spawn-error ' + failureCode(error));
          if (!child.pid) {
            stopped(failureCode(error));
          }
        });
        child.once('close', code => {
          if (child.pid) {
            stopped('exit-' + code);
          }
        });
        child.stderr?.unref?.();
        child.unref();
      } catch (error) {
        stopped(failureCode(error));
      }
    }
    await wait(400);
  }
  log('failed ' + status + ' ' + (reason || 'timeout'));
  if (status === 'other' || reason === 'service-lock') {
    throw new StartFailure('另一个本机服务仍在运行，无法确认归属。请检查剪序托盘，保存草稿后退出旧窗口。');
  }
  if (reason === 'ENOENT') {
    throw new StartFailure('找不到本机 Python 或服务目录。请检查安装路径和 Python 3.12。');
  }
  if (reason === 'port-unavailable') {
    throw new StartFailure('本机服务端口不可用，请检查是否有其他程序占用。');
  }
  if (reason.startsWith('missing-module ')) {
    throw new StartFailure('本机服务缺少模块 ' + reason.slice(15) + '，请核对安装包。');
  }
  throw new StartFailure(running ? '本机服务启动超时。' : '本机服务启动后已退出，已尝试 3 次。');
}

module.exports = { ensureService, startupLog, failureCode, diagnostic, StartFailure };
