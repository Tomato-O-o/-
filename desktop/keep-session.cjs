'use strict';

const { app, Menu, Tray, nativeImage } = require('electron');

// The store assistant opts into protected on-device session restore.
async function flushSession(store, notify, profile) {
  try {
    store.flushStorageData();
    await store.cookies.flushStore();
    await profile?.save();
    return true;
  } catch {
    notify('本机登录数据暂未写入，完全退出后可能需要重新登录。');
    return false;
  }
}

function trayIcon() {
  const pixels = Buffer.alloc(32 * 32 * 4);
  for (let y = 2; y < 30; y += 1) {
    for (let x = 2; x < 30; x += 1) {
      const play = x >= 12 && x <= 23 && Math.abs(y - 16) * 3 <= (23 - x) * 2;
      pixels.writeUInt32LE(play ? 0xff191a1d : 0xffc4f775, (y * 32 + x) * 4);
    }
  }
  return nativeImage.createFromBitmap(pixels, { width: 32, height: 32 });
}

function keepSession(win, store, notify, isBusy, name = '光合工作台', commands = [], profile) {
  let quitting = false;
  let tray;
  const show = () => {
    if (!win.isDestroyed()) {
      if (win.isMinimized()) {
        win.restore();
      }
      win.show();
      win.focus();
    }
  };
  let pending = Promise.resolve(true);
  const save = () => {
    pending = pending.then(() => flushSession(store, notify, profile));
    return pending;
  };
  // Coalesce storage writes without reading cookie names, values or account data.
  let timer;
  const scheduleSave = () => {
    if (!timer && !quitting) {
      timer = setTimeout(() => {
        timer = undefined;
        void save();
      }, 1500);
    }
  };
  store.cookies.on('changed', scheduleSave);
  const quit = async () => {
    if (isBusy()) {
      show();
      notify('正在联测，完成后可从托盘退出。');
      return;
    }
    if (await save() && !isBusy()) {
      app.quit();
    }
  };
  try {
    tray = new Tray(trayIcon());
    tray.setToolTip('剪序 · ' + name + '（关闭窗口保留登录）');
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: '打开剪序 · ' + name, click: show },
      ...commands.map(({ label, run }) => ({
        label,
        click: () => {
          show();
          if (isBusy()) {
            notify('有任务正在进行，请稍后再试。');
            return;
          }
          void run();
        },
      })),
      { type: 'separator' },
      { label: profile ? '保存登录并退出剪序' : '完全退出（下次可能需重新登录）', click: quit },
    ]));
    tray.on('click', show);
  } catch {
    tray?.destroy();
    tray = undefined;
  }
  const reopen = (_event, args) => {
    // The main handler has already brought the works window to the front.
    if (!args?.includes('--shop-works') && !args?.includes('--audit-background')) {
      show();
    }
  };
  app.on('second-instance', reopen);
  app.on('before-quit', () => { quitting = true; });
  win.webContents.on('will-prevent-unload', () => { quitting = false; });
  win.on('session-end', () => { quitting = true; });
  win.on('close', event => {
    if (quitting || !tray) {
      return;
    }
    event.preventDefault();
    win.hide();
    void save();
  });
  win.once('closed', () => {
    clearTimeout(timer);
    store.cookies.removeListener('changed', scheduleSave);
    profile?.dispose();
    app.removeListener('second-instance', reopen);
    tray?.destroy();
  });
  return { save, hasTray: Boolean(tray) };
}

module.exports = { keepSession, flushSession };
