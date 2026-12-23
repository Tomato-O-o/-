'use strict';

// One resumable batch per shop in this local profile. Never put file bytes into IndexedDB.
const table = 'batches';
const states = new Set(['新增', '已在库', '正在导入', '待核对', '未发送', '失败']);
const unavailable = '无法读写本机续传记录，请检查磁盘空间并重新打开「导入与复核」。';
const changed = '本批记录已在其他窗口变化，请重新打开「导入与复核」后核对。';
let database;

function open() {
  if (!database) {
    database = new Promise((resolve, reject) => {
      const request = indexedDB.open('jianxu-material-import', 1);
      request.onupgradeneeded = () => request.result.createObjectStore(table);
      request.onerror = () => reject(new Error(unavailable));
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => db.close();
        db.onclose = () => { database = null; };
        resolve(db);
      };
    }).catch(() => {
      database = null;
      throw new Error(unavailable);
    });
  }
  return database;
}

function range(shop) {
  return IDBKeyRange.bound([shop, -1], [shop, Number.MAX_SAFE_INTEGER]);
}

function record(item) {
  const { file, state, detail, id, indexState } = item;
  const { name, size, lastModified } = file;
  const pending = state === '未发送' || state === '待核对' || state === '正在导入';
  const handle = pending ? item.handle : undefined;
  return { state, detail, id, indexState, handle, file: { name, size, lastModified } };
}

export async function loadUpload(shop) {
  const db = await open();
  const records = await new Promise((resolve, reject) => {
    const tx = db.transaction(table);
    const read = tx.objectStore(table).getAll(range(shop));
    tx.oncomplete = () => resolve(read.result);
    tx.onabort = () => reject(new Error(unavailable));
  });
  if (!records.length) {
    return null;
  }
  const [header, ...items] = records;
  if (header.shop !== shop || !header.revision || !items.length || header.count !== items.length
      || items.some(item => !states.has(item.state) || typeof item.file?.name !== 'string'
        || !Number.isSafeInteger(item.file.size) || item.file.size < 0)) {
    throw new Error('续传记录不完整，已停止发送，请先核对素材库。');
  }
  for (const item of items) {
    if (item.state === '正在导入') {
      item.state = '待核对';
      item.detail = '上次发送时中断，先核对回执，不会重复发送';
    }
  }
  return { shop, items, revision: header.revision, paused: true };
}

// Compare and update the revision in the same transaction as the touched file.
// A late response or a second window must never overwrite a newer batch.
async function commit(batch, item, remove) {
  const db = await open();
  const { shop, items } = batch;
  const revision = crypto.randomUUID();
  const index = item ? items.indexOf(item) : -1;
  if (!shop || !items.length || (item && index < 0)) {
    throw new Error(unavailable);
  }
  await new Promise((resolve, reject) => {
    const tx = db.transaction(table, 'readwrite', { durability: 'strict' });
    const store = tx.objectStore(table);
    const read = store.get([shop, -1]);
    let reason = unavailable;
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(new Error(reason));
    read.onsuccess = () => {
      if (read.result?.revision !== batch.revision) {
        reason = changed;
        tx.abort();
        return;
      }
      try {
        if (remove) {
          store.delete(range(shop));
          return;
        }
        store.put({ shop, revision, count: items.length }, [shop, -1]);
        if (item) {
          store.put(record(item), [shop, index]);
        } else {
          items.forEach((entry, i) => store.put(record(entry), [shop, i]));
        }
      } catch (error) {
        if (error.name === 'DataCloneError') {
          reason = '本机无法保存文件访问许可，请改用普通选文件方式。';
        }
        tx.abort();
      }
    };
  });
  batch.revision = remove ? undefined : revision;
}

export function saveUpload(batch, item) {
  return commit(batch, item, false);
}

export async function forgetUpload(batch) {
  if (batch?.revision) {
    await commit(batch, null, true);
  }
}

export function withUploadLock(shop, task) {
  return navigator.locks.request(`jianxu-upload:${shop}`, { ifAvailable: true }, lock => {
    if (!lock) {
      throw new Error('本店有其他窗口正在导入，请在原窗口查看进度。');
    }
    return task();
  });
}
