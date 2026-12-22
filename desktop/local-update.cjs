'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { createReadStream } = require('node:fs');
const { createHash, verify, createPublicKey } = require('node:crypto');
const { spawn } = require('node:child_process');

function versionNumber(version) {
  if (typeof version !== 'string' || !/^(?:0|[1-9]\d{0,3})(?:\.(?:0|[1-9]\d{0,3})){2}$/.test(version)) {
    throw new Error('剪序版本号无效。');
  }
  return version.split('.').reduce((number, part) => number * 10000 + Number(part), 0);
}

async function latest(release, current) {
  const file = path.join(release.workspace, '.runtime', 'desktop-release', 'latest.json');
  const stat = await fs.stat(file);
  if (stat.size > 4096) {
    throw new Error('更新信息无效。');
  }
  const { payload, signature } = JSON.parse(await fs.readFile(file, 'utf8'));
  const publicKey = createPublicKey({ format: 'jwk', key: {
    kty: 'OKP', crv: 'Ed25519', x: Buffer.from(release.publicKey, 'base64').toString('base64url'),
  } });
  if (!verify(null, Buffer.from(payload), publicKey, Buffer.from(signature, 'base64'))) {
    throw new Error('更新签名不正确。');
  }
  const data = JSON.parse(payload);
  if (data.product !== 'jianxu-local' || !/^[a-f0-9]{64}$/.test(data.sha256) ||
      !Number.isSafeInteger(data.size) || data.size < 1 || data.size > 2 ** 31) {
    throw new Error('更新信息无效。');
  }
  return versionNumber(data.version) > versionNumber(current) ? data : null;
}

async function stage(release, data, temp) {
  const file = path.join(path.dirname(release.workspace), '剪序安装包.exe');
  const stat = await fs.lstat(file);
  if (!stat.isFile() || stat.size !== data.size) {
    throw new Error('安装包大小不符。');
  }
  const folder = await fs.mkdtemp(path.join(temp, 'jianxu-update-'));
  const copy = path.join(folder, 'JianxuSetup.exe');
  try {
    await fs.copyFile(file, copy, fs.constants.COPYFILE_EXCL);
    const hash = createHash('sha256');
    for await (const chunk of createReadStream(copy)) {
      hash.update(chunk);
    }
    if (hash.digest('hex') !== data.sha256) {
      throw new Error('安装包校验失败。');
    }
    return copy;
  } catch (error) {
    await fs.rm(copy, { force: true });
    await fs.rmdir(folder);
    throw error;
  }
}

function updater({ app, dialog, win, release, isBusy, state, save }) {
  let checking = false;
  const notice = message => dialog.showMessageBox(win, { title: '剪序 · 检查更新', message, buttons: ['知道了'] });
  return async () => {
    if (checking) {
      return;
    }
    checking = true;
    let launched = false;
    try {
      const current = app.getVersion();
      const data = await latest(release, current);
      if (!data) {
        await notice('剪序 ' + current + ' 已是本机发布的最新版本。');
        return;
      }
      let indexing = 0;
      const idle = async () => {
        const server = await state();
        indexing = server.indexing || 0;
        return !server.busy && !isBusy();
      };
      if (!await idle()) {
        await notice('发现新版 ' + data.version + '，请等素材处理、剪辑或上传结束后再更新。');
        return;
      }
      const answer = await dialog.showMessageBox(win, {
        title: '更新剪序', message: '剪序 ' + current + ' → ' + data.version,
        detail: (indexing ? '还有 ' + indexing + ' 条素材正在建索引，更新后自动续接。' : '') +
          '请先保存草稿。剪序将保存店铺登录并重启，平台要求验证时仍需本人确认。',
        buttons: ['更新并重启', '稍后'], defaultId: 1, cancelId: 1,
      });
      if (answer.response !== 0) {
        return;
      }
      const file = await stage(release, data, app.getPath('temp'));
      if (!await save() || !await idle()) {
        await notice('有任务正在进行或登录状态未保存，本次未更新。');
        return;
      }
      // Only launch once every window has accepted the normal quit event.
      const install = () => {
        const child = spawn(file, ['/SILENT', '/NORESTART', '/JXUPDATE=1'], {
          detached: true, stdio: 'ignore', windowsHide: false,
        });
        child.on('error', () => dialog.showErrorBox('剪序', '更新启动失败，请打开工作区里的剪序安装包。'));
        child.unref();
      };
      app.once('will-quit', install);
      win.webContents.once('will-prevent-unload', () => {
        app.removeListener('will-quit', install);
        checking = false;
      });
      launched = true;
      app.quit();
    } catch (error) {
      const reason = error.code === 'ENOENT' ? '未找到本机更新包，请检查工作区是否可用。' :
        '更新信息无法读取或校验未通过，请检查本机发布包和服务。';
      await notice(reason + ' 已保留当前版本。');
    } finally {
      if (!launched) {
        checking = false;
      }
    }
  };
}

module.exports = { latest, stage, updater };
