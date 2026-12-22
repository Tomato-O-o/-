'use strict';

const assert = require('node:assert/strict');
const { createHash, generateKeyPairSync, sign } = require('node:crypto');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const { test } = require('node:test');
const { latest, stage, updater } = require('./local-update.cjs');

async function fixture(t) {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), 'jx-test-'));
  t.after(() => fs.rm(base, { recursive: true, force: true }));
  const workspace = path.join(base, 'source');
  const manifest = path.join(workspace, '.runtime', 'desktop-release', 'latest.json');
  await fs.mkdir(path.dirname(manifest), { recursive: true });
  const file = path.join(base, '剪序安装包.exe');
  await fs.writeFile(file, 'abc');
  const { privateKey, publicKey } = generateKeyPairSync('ed25519');
  const release = { workspace, publicKey: publicKey.export({ format: 'jwk' }).x };
  const payload = JSON.stringify({ product: 'jianxu-local', version: '1.10.0', size: 3,
    sha256: createHash('sha256').update('abc').digest('hex') });
  const signature = sign(null, Buffer.from(payload), privateKey).toString('base64');
  await fs.writeFile(manifest, JSON.stringify({ payload, signature }));
  return { base, file, manifest, release, payload, signature };
}

test('validated upgrade, numeric comparison, same version, downgrade and tampering', async t => {
  const { base, file, manifest, release, payload, signature } = await fixture(t);
  const data = await latest(release, '1.9.0');
  assert.equal(data.version, '1.10.0');
  assert.equal(await latest(release, '1.10.0'), null);
  assert.equal(await latest(release, '2.0.0'), null);
  assert.equal(await fs.readFile(await stage(release, data, base), 'utf8'), 'abc');
  await fs.writeFile(file, 'bad');
  await assert.rejects(stage(release, data, base), /校验/);
  await fs.writeFile(manifest, JSON.stringify({ payload: payload.replace('1.10', '9.10'), signature }));
  await assert.rejects(latest(release, '1.0.0'), /签名/);
});

test('no update on active jobs, repeated clicks, declined update or missing manifest', async t => {
  const { manifest, release } = await fixture(t);
  let busy = true;
  const prompts = [];
  const check = updater({ app: { getVersion: () => '1.0.0' }, win: {},
    release, isBusy: () => false, state: async () => ({ busy, indexing: 30 }),
    dialog: { showMessageBox: async (_, options) => {
      prompts.push(options.message);
      return { response: 1 };
    } } });
  await Promise.all([check(), check()]);
  assert.equal(prompts.length, 1);
  assert.match(prompts[0], /任务|处理/);
  busy = false;
  await check();
  assert.match(prompts[1], /1\.10\.0/);
  await fs.unlink(manifest);
  await check();
  assert.match(prompts[2], /未找到/);
});
