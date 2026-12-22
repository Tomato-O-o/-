'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { localOrigin, isStage, isForm, isPublisher } = require('./policy.cjs');
const { readShop } = require('./form.cjs');

const runtime = path.join(require('./paths.cjs').root, '.runtime');
const hex = /^[a-f0-9]{64}$/;
function validPlan(plan) {
  const validText = (value, limit) => typeof value === 'string' && value.trim().length > 0 &&
    value.length <= limit && !/[\u0000-\u001f]/.test(value);
  return Boolean(plan && /^[a-f0-9]{32}$/.test(plan.movie) &&
    hex.test(plan.digest) && hex.test(plan.fingerprint) &&
    typeof plan.itemId === 'string' && /^[1-9]\d{0,18}$/.test(plan.itemId) &&
    validText(plan.product, 100) && validText(plan.title, 30) && validText(plan.description, 1000));
}

async function readPlan() {
  const text = await fs.readFile(path.join(runtime, 'guanghe-trial.json'), 'utf8');
  const plan = JSON.parse(text);
  if (!validPlan(plan)) {
    throw new Error('单条联测配置不正确');
  }
  return Object.freeze(plan);
}

async function loadMovie(plan) {
  const get = async suffix => {
    const res = await fetch(localOrigin + '/guanghe/' + plan.movie + suffix, {
      redirect: 'error', signal: AbortSignal.timeout(20000),
    });
    if (!res.ok) {
      throw new Error('成片不可读');
    }
    return res;
  };
  const info = await (await get('')).json();
  if (info.fingerprint !== plan.fingerprint ||
      info.blockers.some(message => /授权|停用|限制使用|送审记录|原件不可读/.test(message))) {
    throw new Error('成片或使用授权已变化');
  }
  const response = await get('/video');
  const size = Number(response.headers.get('content-length'));
  if (!size || size > 32 * 1024 * 1024 || !response.headers.get('content-type')?.startsWith('video/mp4')) {
    throw new Error('联测仅支持 32 MB 以内的 MP4');
  }
  const buffer = Buffer.from(await response.arrayBuffer());
  if (buffer.length !== size || createHash('sha256').update(buffer).digest('hex') !== plan.digest) {
    throw new Error('文件与计划不符');
  }
  return buffer.toString('base64');
}

async function reserve(file, plan) {
  await fs.writeFile(file, JSON.stringify({
    movie: plan.movie, itemId: plan.itemId, digest: plan.digest, time: new Date().toISOString(),
    state: '已占用上传次数，请查看光合页面确认结果，禁止自动重传',
  }), { flag: 'wx' });
}

async function runTrial(plan, stage, remote, frame, report) {
  const receipt = path.join(runtime, 'guanghe-upload-' + plan.digest + '.json');
  const current = () => !stage.isDestroyed() && isStage(stage.getURL()) &&
    new URL(stage.getURL()).searchParams.get('movie') === plan.movie &&
    !remote.isDestroyed() && isPublisher(remote.getURL()) && !frame.detached && isForm(frame.url);
  const check = () => {
    if (!current()) {
      throw new Error('页面已变化');
    }
  };
  const adapter = await fs.readFile(path.join(__dirname, 'trial-form.js'), 'utf8');
  const { itemId, product, title, description } = plan;
  const fields = { itemId, product, title, description };
  const call = async (step, data = '') => {
    check();
    const args = JSON.stringify([step, fields, data]);
    const result = await frame.executeJavaScript('(' + adapter + ')(...' + args + ')', true);
    check();
    if (!result?.ok) {
      throw new Error(String(result?.error || '表单状态不明').slice(0, 125));
    }
    return result;
  };
  try {
    const before = await call('check');
    if (!before.uploaded) {
      try {
        await fs.stat(receipt);
        return { error: '该文件已有上传尝试，请核对光合记录。不会重复上传。' };
      } catch (error) {
        if (error.code !== 'ENOENT') {
          throw error;
        }
      }
      const bytes = await loadMovie(plan);
      if (!before.linked) {
        report('正在按 ID 核对本店商品');
        check();
        const result = await frame.executeJavaScript('(' + readShop.toString() +
          ')("search",' + JSON.stringify(itemId) + ')');
        check();
        if (!result?.list?.some(item => item.id === itemId && item.name.includes(product))) {
          return { error: '当前店铺未找到编号和名称均匹配的商品，已停止。' };
        }
        await call('associate');
      }
      report('已选商品，正在检查上传区域');
      await call('ready');
      await reserve(receipt, plan);
      report('正在上传一条 MP4，请勿刷新或切换账号');
      await call('upload', bytes);
    } else {
      const prior = JSON.parse(await fs.readFile(receipt, 'utf8'));
      if (prior.movie !== plan.movie || prior.itemId !== itemId || !before.sameUpload) {
        return { error: '光合已有其他视频或页面已变化，未覆盖内容。' };
      }
    }
    report('正在填写标题和描述并回读');
    await call('write');
    return { message: '已核对商品、视频、标题和描述。停在光合表单，未发布。' };
  } catch (error) {
    const message = /^[\u4e00-\u9fff]/.test(error.message) ? error.message.slice(0, 125) :
      '联测中断，请核对右侧页面，未自动重试。';
    return { error: message };
  }
}

module.exports = { readPlan, runTrial, validPlan, reserve, loadMovie };
