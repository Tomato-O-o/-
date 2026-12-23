'use strict';

// A batch belongs to one shop. Only unsent files can be resumed.
const materialUpload = (() => {
  function needsAttention(item) {
    return item.state === '失败' || item.state === '待核对'
      || item.indexState === 'failed' || !!item.unverified;
  }

  function progress({ items }) {
    const counts = { 新增: 0, 已在库: 0, 正在导入: 0, 未发送: 0, 待核对: 0, 失败: 0 };
    const total = items.length;
    let current = '';
    let issues = 0;
    let indexing = 0;
    for (const item of items) {
      if (Object.hasOwn(counts, item.state)) {
        counts[item.state] += 1;
      }
      if (item.state === '正在导入') {
        current = item.file.name;
      }
      if (needsAttention(item)) {
        issues += 1;
      }
      if (item.indexState === 'queued' || item.indexState === 'processing') {
        indexing += 1;
      }
    }
    // Only receipts count. Even the final file of a large batch must not round up to 100%.
    const received = counts.新增 + counts.已在库;
    const rounded = total ? Math.round((received / total) * 1000) / 10 : 0;
    const percent = received === total ? rounded : Math.min(99.9, rounded);
    return { counts, total, current, received, percent, issues, indexing };
  }

  function select(files, shop, validate) {
    return {
      shop,
      items: files.map(file => {
        const [problem] = validate([file]).errors;
        return { file, state: problem ? '失败' : '未发送', detail: problem || '' };
      }),
    };
  }

  function identity(file) {
    return JSON.stringify([file.name, file.size, file.lastModified]);
  }

  function needsSource(item) {
    return ['未发送', '待核对'].includes(item.state) && !(item.file instanceof File);
  }

  function reconnect(batch, files, handles = []) {
    const sources = new Map();
    const unique = new Set();
    const ambiguous = new Set();
    for (const item of batch.items) {
      const key = identity(item.file);
      if (unique.has(key)) {
        ambiguous.add(key);
      }
      unique.add(key);
    }
    files.forEach((file, index) => {
      const key = identity(file);
      if (sources.has(key)) {
        ambiguous.add(key);
      }
      sources.set(key, { file, handle: handles[index] });
    });
    let count = 0;
    for (const item of batch.items.filter(needsSource)) {
      const key = identity(item.file);
      if (sources.has(key) && !ambiguous.has(key)) {
        Object.assign(item, sources.get(key));
        count += 1;
      }
    }
    return count;
  }

  async function readOriginal(item) {
    if (item.file instanceof File) {
      return true;
    }
    try {
      const file = await item.handle?.getFile();
      if (file && identity(file) === identity(item.file)) {
        item.file = file;
        return true;
      }
    } catch {
      // Permissions can expire between sessions. Ask for a fresh selection below.
    }
    item.handle = undefined;
    item.detail = '原片不可读或已变化，请重新选择原文件';
    return false;
  }

  async function send(batch, request, update, { save, skipUncertain = false } = {}) {
    const pending = batch.items.filter(item => item.state === '未发送');
    if (!pending.length || batch.items.some(item => item.state === '正在导入'
        || (!skipUncertain && item.state === '待核对'))) {
      return;
    }
    const service = await request('/materials/status');
    if (!service.canImport || !service.shops.includes(batch.shop)) {
      throw new Error('店铺或导入服务已变化，请核对后再导入。');
    }
    for (const item of pending) {
      if (batch.paused || item.state !== '未发送') {
        return;
      }
      if (!(await readOriginal(item))) {
        throw new Error(item.detail);
      }
      if (batch.paused || item.state !== '未发送') {
        return;
      }
      const form = new FormData();
      form.append('media', item.file);
      item.state = '正在导入';
      item.detail = '';
      if (save) {
        try {
          await save(batch, item);
        } catch (error) {
          item.state = '未发送';
          throw error;
        }
      }
      update(batch);
      try {
        const result = await request('/library', form);
        const row = result.added[0];
        if (row?.id) {
          item.id = row.id;
          item.state = result.duplicates.length ? '已在库' : '新增';
          item.indexState = row.indexState;
          item.detail = row.materialMatch || '';
        } else if (result.errors.length) {
          item.state = '失败';
          item.detail = result.errors.join('、');
        } else {
          throw new Error('缺少本次回执');
        }
      } catch (error) {
        if (error.status >= 400 && error.status < 500 && error.status !== 408) {
          item.state = '失败';
          item.detail = error.message;
        } else {
          item.state = '待核对';
          item.detail = '没有收到入库回执，恢复连接后请核对，勿重复发送';
        }
        if (save) {
          await save(batch, item);
        }
        update(batch);
        break;
      }
      if (save) {
        await save(batch, item);
      }
      update(batch);
    }
  }

  async function reconcile(batch, rows) {
    const byId = new Map(rows.map(row => [row.id, row]));
    for (const item of batch.items) {
      if (item.state === '待核对') {
        // Large videos must not allocate a second gigabyte just to check a lost response.
        if (item.file.size > 128 * 1024 ** 2) {
          item.detail = '大文件请在队列核对原片，未重传';
          continue;
        }
        if (!(await readOriginal(item))) {
          continue;
        }
        try {
          const digest = await crypto.subtle.digest('SHA-256', await item.file.arrayBuffer());
          const hex = new Uint8Array(digest);
          item.id = Array.from(hex, byte => byte.toString(16).padStart(2, '0')).join('');
        } catch {
          item.detail = '读不到所选原片，请在队列核对，未重传';
          continue;
        }
      }
      const row = byId.get(item.id);
      if (row && row.state !== '原件异常') {
        item.unverified = false;
        item.indexState = row.process?.indexState || item.indexState;
        if (item.state === '待核对') {
          item.state = '已在库';
        }
        item.detail = [row.category, row.state].filter(Boolean).join(' · ');
      } else if (item.id) {
        item.unverified = true;
        item.detail = row ? '原件异常，请核对文件' : '本次列表未查到，请稍后核对，未重传';
      }
    }
  }

  return { select, send, reconcile, progress, needsAttention, needsSource, reconnect };
})();

if (typeof module === 'object') {
  module.exports = materialUpload;
}
