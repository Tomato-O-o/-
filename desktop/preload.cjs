'use strict';

const { contextBridge, ipcRenderer } = require('electron');

const origin = process.argv.includes('--batch-review') ? 'http://127.0.0.1:18731' : 'http://127.0.0.1:18730';
if (location.origin === origin && location.pathname === '/' && process.argv.includes('--product-assist')) {
  contextBridge.exposeInMainWorld('jianxuWorks', {
    onStatus: callback => {
      ipcRenderer.on('works-status', (_event, message) => callback(message));
    },
  });
}
if (location.origin === origin && location.pathname === '/guanghe') {
  contextBridge.exposeInMainWorld('jianxuBrowser', {
    action: (op, term) => ipcRenderer.invoke('guanghe-action', op, term),
    onShop: callback => {
      ipcRenderer.on('shop-destination', (_event, target) => callback(target));
    },
    onStatus: callback => {
      ipcRenderer.on('guanghe-status', (_event, status) => callback(status));
    },
  });
}
