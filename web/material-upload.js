'use strict';

// A batch belongs to one window and one shop. Only unsent files can be resumed.
const materialUpload = (() => {
  function select(files, shop, validate) {
    return {
      shop,
      items: files.map(file => {
        const [problem] = validate([file]).errors;
        return { file, state: problem ? '失败' : '未发送', detail: problem || '' };
      }),
    };
  }

  async function send(batch, request, update) {
    const pending = batch.items.filter(item => item.state === '未发送');
    if (!pending.length || batch.items.some(item => ['待核对', '正在导入'].includes(item.state))) {
      return;
    }
    const service = await request('/materials/status');
    if (!service.canImport || !service.shops.includes(batch.shop)) {
      throw new Error('店铺或导入服务已变化，请核对后再导入。');
    }
    for (const item of pending) {
      if (item.state !== '未发送') {
        return;
      }
      const form = new FormData();
      form.append('media', item.file);
      item.state = '正在导入';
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
        update(batch);
        break;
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
        if (item.state === '待核对') {
          item.state = '已在库';
        }
        item.detail = [row.category, row.state].filter(Boolean).join(' · ');
      } else if (item.id) {
        item.detail = row ? '原件异常，请核对文件' : '本次列表未查到，请稍后核对，未重传';
      }
    }
  }

  return { select, send, reconcile };
})();

if (typeof module === 'object') {
  module.exports = materialUpload;
}
