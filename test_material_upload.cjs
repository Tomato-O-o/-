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

test('暂停先等当前文件回执，恢复只发后续文件，每次请求前后均保存', async () => {
  const batch = create();
  const log = [];
  const save = async (current, item) => {
    assert.equal(current, batch);
    log.push(item.state);
  };
  const request = async (path, form) => {
    if (!form) {
      return status;
    }
    const name = form.get('media').name;
    log.push(name);
    if (name === files[0].name) {
      batch.paused = true;
    }
    return ok(name);
  };
  await upload.send(batch, request, render, { save });
  assert.deepEqual(log, ['正在导入', files[0].name, '新增']);
  batch.paused = false;
  await upload.send(batch, request, render, { save });
  assert.deepEqual(log, files.flatMap(file => ['正在导入', file.name, '新增']));
});

test('续传记录写入失败不能发出请求，回执后落盘失败也不继续下一份', async () => {
  const batch = create();
  const sent = [];
  const request = async (path, form) => {
    if (!form) {
      return status;
    }
    sent.push(form.get('media').name);
    return ok('a');
  };
  const fail = async () => { throw new Error('无法保存'); };
  await assert.rejects(upload.send(batch, request, render, { save: fail }), /无法保存/);
  assert.equal(sent.length, 0);
  assert.equal(batch.items[0].state, '未发送');
  const save = async (current, item) => {
    if (item.state === '新增') {
      await fail();
    }
  };
  await assert.rejects(upload.send(batch, request, render, { save }), /无法保存/);
  assert.deepEqual(sent, [files[0].name]);
  assert.equal(batch.items[0].state, '新增');
});

test('重开只接回唯一匹配的未完成文件，同名修改、歧义和已完成均不接入', () => {
  const batch = create();
  const metadata = ({ name, size, lastModified }) => ({ name, size, lastModified });
  batch.items.forEach(item => { item.file = metadata(item.file); });
  batch.items[0].state = '新增';
  const file = files[1];
  const changed = new File([file.name], file.name, { lastModified: file.lastModified + 1 });
  assert.equal(upload.reconnect(batch, [files[0], changed]), 0);
  assert.equal(upload.reconnect(batch, [file, file]), 0);
  batch.items.push({ ...batch.items[2] });
  assert.equal(upload.reconnect(batch, files), 1);
  assert.equal(batch.items[1].file, file);
  assert.ok(upload.needsSource(batch.items[2]));
});

test('文件访问许可丢失可重新选择，跳过缺回执项也不得重传它', async () => {
  const batch = create();
  const item = batch.items[1];
  const { name, size, lastModified } = item.file;
  item.file = { name, size, lastModified };
  item.handle = { async getFile() { throw new Error('读取许可已失效'); } };
  batch.items[0].state = '待核对';
  const sent = [];
  const request = async (path, form) => {
    if (!form) {
      return status;
    }
    sent.push(form.get('media').name);
    return ok('id');
  };
  const options = { skipUncertain: true };
  await assert.rejects(upload.send(batch, request, render, options), /原片不可读/);
  assert.equal(sent.length, 0);
  assert.equal(upload.reconnect(batch, files), 1);
  await upload.send(batch, request, render, options);
  assert.deepEqual(sent, files.slice(1).map(file => file.name));
  assert.equal(batch.items[0].state, '待核对');
  assert.equal(upload.progress(batch).percent, 66.7);
});

test('整批进度只用新增与已在库的回执，和当前文件、未发送、识别状态分开', () => {
  const make = (count, state) => Array.from({ length: count }, () => ({ state }));
  const items = [
    ...make(80, '已在库'),
    ...make(125, '新增'),
    { state: '正在导入', file: { name: '当前.mp4' } },
    ...make(1809, '未发送'),
  ];
  items[0].indexState = 'queued';
  items[1].indexState = 'processing';
  assert.deepEqual(upload.progress({ items }), {
    counts: { 新增: 125, 已在库: 80, 正在导入: 1, 未发送: 1809, 待核对: 0, 失败: 0 },
    total: 2015,
    current: '当前.mp4',
    received: 205,
    percent: 10.2,
    issues: 0,
    indexing: 2,
  });
});

test('空批次和全部失败为零，最后一份未核对时即使四舍五入也不能显示 100%', () => {
  assert.equal(upload.progress({ items: [] }).percent, 0);
  const invalid = upload.select([new File([], '空文件.mp4')], '甲', intake.batches);
  assert.equal(upload.progress(invalid).percent, 0);
  assert.equal(upload.progress(invalid).issues, 1);
  const items = Array.from({ length: 2014 }, () => ({ state: '新增' }));
  items.push({ state: '待核对' });
  assert.equal(upload.progress({ items }).percent, 99.9);
  assert.equal(upload.progress({ items }).issues, 1);
  items.at(-1).state = '已在库';
  assert.equal(upload.progress({ items }).percent, 100);
});

test('核对时识别失败或原件异常单列，修复后更新明细，保留原始回执', async () => {
  const batch = create();
  await upload.send(batch, async (path, form) => form ? ok(form.get('media').name) : status, render);
  assert.equal(upload.progress(batch).indexing, 3);
  const rows = files.map(file => ({ id: file.name, process: { indexState: 'ready' } }));
  await upload.reconcile(batch, [
    { ...rows[0], process: { indexState: 'failed' } },
    { ...rows[1], state: '原件异常' },
  ]);
  assert.equal(upload.progress(batch).received, 3);
  assert.equal(upload.progress(batch).issues, 3);
  assert.equal(batch.items.filter(upload.needsAttention).length, 3);
  await upload.reconcile(batch, rows);
  assert.equal(upload.progress(batch).issues, 0);
  assert.equal(upload.progress(batch).indexing, 0);
  assert.equal(upload.progress(batch).percent, 100);
});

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
  assert.equal(upload.progress(batch).percent, 33.3);
  await upload.reconcile(batch, [{ name: files[1].name, id: 'other' }]);
  assert.equal(batch.items[1].state, '待核对');
  await upload.send(batch, assert.fail, render);
  const id = createHash('sha256').update(files[1].name).digest('hex');
  await upload.reconcile(batch, [{ id, name: '另一个文件名.mp4' }]);
  assert.equal(batch.items[1].state, '已在库');
  assert.equal(upload.progress(batch).percent, 66.7);
  await upload.send(batch, request, render);
  assert.deepEqual(sent, files.map(x => x.name));
  assert.equal(upload.progress(batch).percent, 100);
});

test('明确失败、重复、成功各自保留，跨店不发送', async () => {
  const batch = create();
  await assert.rejects(upload.send(batch, async () => ({ ...status, shops: ['乙'] }), render));
  const results = [status, { ...ok('a'), duplicates: ['1.mp4'] },
    { added: [], errors: ['坏文件'] }, ok('c')];
  await upload.send(batch, async () => results.shift(), render);
  assert.deepEqual(batch.items.map(x => x.state), ['已在库', '失败', '新增']);
  assert.equal(upload.progress(batch).percent, 66.7);
  assert.equal(upload.progress(batch).issues, 1);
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
