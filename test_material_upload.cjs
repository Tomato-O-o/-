'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const intake = require('./web/intake.js');
const upload = require('./web/material-upload.js');
const { materialService } = require('./desktop/material-service.cjs');

const status = { canImport: true, shops: ['甲'] };
const files = ['1.mp4', '1 (2).mp4', '1 (3).mp4'].map(name => new File([name], name));
const create = () => upload.select(files, '甲', intake.batches);
const render = () => {};
const ok = id => ({ added: [{ id, indexState: 'queued' }], errors: [], duplicates: [] });

test('导入前断线时三份未发送，恢复后逐份收到回执', async () => {
  const batch = create();
  await assert.rejects(upload.send(batch, async () => { throw new Error('断开'); }, render));
  assert.ok(batch.items.every(x => x.state === '未发送'));
  const request = async (path, form) => form ? ok(form.get('media').name) : status;
  await Promise.all([upload.send(batch, request, render), upload.send(batch, request, render)]);
  assert.deepEqual(batch.items.map(x => x.id), files.map(x => x.name));
  await upload.send(batch, assert.fail, render);
});

test('中途断线不会重传，核对内容而非文件名，只续传未发送项', async () => {
  const batch = create();
  const sent = [];
  const request = async (path, form) => {
    if (!form) {
      return status;
    }
    sent.push(form.get('media').name);
    if (sent.length === 2) {
      throw new Error('回执中断');
    }
    return ok('asset' + sent.length);
  };
  await upload.send(batch, request, render);
  assert.deepEqual(batch.items.map(x => x.state), ['新增', '待核对', '未发送']);
  await upload.reconcile(batch, [{ name: files[1].name, id: 'other' }]);
  assert.equal(batch.items[1].state, '待核对');
  await upload.send(batch, assert.fail, render);
  const id = createHash('sha256').update(files[1].name).digest('hex');
  await upload.reconcile(batch, [{ id, name: '另一个文件名.mp4' }]);
  assert.equal(batch.items[1].state, '已在库');
  await upload.send(batch, request, render);
  assert.deepEqual(sent, files.map(x => x.name));
});

test('明确失败、重复、成功各自保留，跨店不发送', async () => {
  const batch = create();
  await assert.rejects(upload.send(batch, async () => ({ ...status, shops: ['乙'] }), render));
  const results = [status, { ...ok('a'), duplicates: ['1.mp4'] },
    { added: [], errors: ['坏文件'] }, ok('c')];
  await upload.send(batch, async () => results.shift(), render);
  assert.deepEqual(batch.items.map(x => x.state), ['已在库', '失败', '新增']);
});

test('仅拒绝连接时重启，慢请求和并发检查不重复拉起', async () => {
  let attempts = 0;
  let time = 0;
  let code = 'ETIMEDOUT';
  const check = async () => { throw new Error('服务检查', { cause: { code } }); };
  const recover = materialService(check, async () => { attempts += 1; }, () => time);
  await recover();
  assert.equal(attempts, 0);
  code = 'ECONNREFUSED';
  await Promise.all([recover(), recover()]);
  await recover();
  assert.equal(attempts, 1);
  for (let i = 0; i < 4; i += 1) {
    time += 31000;
    await recover();
  }
  assert.equal(attempts, 3);
});
