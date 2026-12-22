'use strict';

const path = require('node:path');
const fs = require('node:fs/promises');
const { createHash } = require('node:crypto');
const { reserve, validPlan } = require('./trial.cjs');
const { rememberUpload } = require('./works.cjs');
const { localOrigin, isStage, isPublisher, isForm } = require('./policy.cjs');

// Executed only in the Guanghe product form. Listen to the operator's own confirmation.
// Do not select a product, confirm a dialog, read account data or submit the form.
function watchProduct(mode = 'once') {
  const visible = node => node?.getClientRects().length > 0;
  const compact = node => (node.innerText || '').replace(/\s/g, '');
  const readCard = modal => {
    const tab = modal.querySelector('[role=tab][aria-selected=true]');
    if (!tab || compact(tab) !== '本店商品') {
      return { error: '请从“本店商品”中选择。' };
    }
    const boxes = modal.querySelectorAll('input[type=checkbox]:checked');
    const checked = boxes.length ? boxes : modal.querySelectorAll('[role=checkbox][aria-checked=true]');
    if (checked.length !== 1) {
      return { error: '没有读到唯一勾选商品，请核对本店商品列表。' };
    }
    let row = checked[0].parentElement;
    while (row && row !== modal) {
      const links = [...row.querySelectorAll('a[href]')].filter(visible);
      const images = [...row.querySelectorAll('img')].filter(visible);
      if (links.length && images.length) {
        const ids = new Set();
        for (const link of links) {
          const url = new URL(link.href);
          const id = url.searchParams.get('id');
          if (!['https://item.taobao.com', 'https://detail.tmall.com'].includes(url.origin) ||
              url.username || url.password || url.pathname !== '/item.htm' ||
              url.searchParams.getAll('id').length !== 1 || !/^[1-9]\d{0,18}$/.test(id || '')) {
            return { error: '商品链接不明确，请核对商品 ID。' };
          }
          ids.add(id);
        }
        const name = links.map(link => link.innerText.trim()).find(Boolean);
        const image = images[0].src.match(/\/([^/]+?\.(?:jpg|jpeg|png|webp))(?:_|[?#]|$)/i)?.[1];
        if (ids.size === 1 && name && image && row.querySelectorAll('input[type=checkbox]').length <= 1) {
          const product = { itemId: [...ids][0], name: name.slice(0, 100), image };
          if (images.length === 1) {
            product.imageUrl = images[0].src.split(/[?#]/)[0];
          }
          return product;
        }
        break;
      }
      row = row.parentElement;
    }
    return { error: '无法核对商品卡片和缩略图，未填入。' };
  };
  // One listener per publisher document. A confirmation during matching/upload is queued
  // until the desktop can consume it. Only the latest selection belongs to the current form.
  if (!document.jianxuReadSelection) {
    let pending;
    let previous = '';
    let waiting;
    const currentLink = () => {
      const sections = [...document.querySelectorAll('span,div,p,i')].filter(el =>
        visible(el) && compact(el) === '1/6' && ![...el.children].some(child => compact(child) === '1/6'));
      if (sections.length !== 1) {
        return null;
      }
      let box = sections[0].parentElement;
      while (box && box !== document.body && !compact(box).includes('关联商品')) {
        box = box.parentElement;
      }
      if (!box || box === document.body || /发布设置|立即发布|上传视频/.test(compact(box))) {
        return null;
      }
      const cards = [...box.querySelectorAll('a[href], [data-item-id]')].filter(visible);
      const images = [...box.querySelectorAll('img')].filter(visible);
      const image = images[0]?.src.match(/\/([^/]+?\.(?:jpg|jpeg|png|webp))(?:_|[?#]|$)/i)?.[1];
      if (cards.length !== 1 || images.length !== 1 || !image) {
        return null;
      }
      const card = cards[0];
      const link = card.href && URL.canParse(card.href) ? new URL(card.href) : null;
      const itemId = card.dataset.itemId || (link && ['https://item.taobao.com','https://detail.tmall.com'].includes(link.origin)
        && link.pathname === '/item.htm' && link.searchParams.get('id'));
      const name = (card.title || card.innerText || images[0].alt || '').trim();
      return /^[1-9]\d{0,18}$/.test(itemId) && name ? { itemId, name, image, imageUrl: images[0].src.split(/[?#]/)[0] } : null;
    };
    const take = () => {
      const next = pending;
      pending = null;
      if (next) {
        previous = next.itemId || '';
        return next;
      }
      const linked = currentLink();
      if (linked && linked.itemId !== previous) {
        previous = linked.itemId;
        return linked;
      }
      return null;
    };
    Object.defineProperty(document, 'jianxuReadSelection', { value: take });
    const onClick = event => {
      if (!event.isTrusted) {
        return;
      }
      const button = event.target.closest('button,[role=button]');
      const modal = button?.closest('[role=dialog],.next-dialog');
      if (!visible(button) || button.disabled || compact(button) !== '确定' ||
          !modal?.innerText.includes('本店商品') || !modal.querySelector('input[role=searchbox]')) {
        return;
      }
      pending = readCard(modal);
      if (waiting) {
        waiting(take());
      }
    };
    if (mode === 'once') {
      return new Promise(resolve => {
        const timer = setTimeout(() => resolve(null), 4000);
        waiting = value => {
          clearTimeout(timer);
          waiting = null;
          resolve(value);
        };
        document.addEventListener('click', onClick, true);
      });
    }
    document.addEventListener('click', onClick, true);
  }
  return mode === 'install' ? null : document.jianxuReadSelection();
}

// Recheck the committed thumbnail, not the cards still visible in the product chooser.
async function confirmProduct(product) {
  const all = (selector, scope = document) => [...scope.querySelectorAll(selector)];
  const visible = node => node?.getClientRects().length > 0;
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
  const modal = () => all('[role=dialog],.next-dialog').some(visible);
  const linked = () => {
    if (modal() || !document.documentElement.hasAttribute('data-jianxu-preview')) {
      return false;
    }
    const nodes = all('div,span,p,label,strong,i');
    const compact = node => (node.innerText || '').replace(/\s/g, '');
    const labels = nodes.filter(node => ['关联商品', '*关联商品'].includes(compact(node)) && visible(node));
    const counters = nodes.filter(node => compact(node) === '1/6' && visible(node) &&
      ![...node.children].some(child => compact(child) === '1/6'));
    if (counters.length !== 1) {
      return false;
    }
    let section = counters[0].parentElement;
    while (section && section !== document.body) {
      if (labels.some(label => section.contains(label))) {
        if (/发布设置|立即发布|上传视频/.test(compact(section))) {
          return false;
        }
        const itemIds = all('a[href], [data-item-id]', section).filter(visible).map(el =>
          el.dataset?.itemId || (el.href && URL.canParse(el.href) && new URL(el.href).searchParams.get('id'))).filter(Boolean);
        if (itemIds.some(id => id !== product.itemId)) {
          return false;
        }
        const matches = all('img', section).filter(image => visible(image) &&
          image.src.match(/\/([^/]+?\.(?:jpg|jpeg|png|webp))(?:_|[?#]|$)/i)?.[1] === product.image);
        return matches.length === 1;
      }
      section = section.parentElement;
    }
    return false;
  };
  for (let i = 0; i < 18 && !linked(); i += 1) {
    await pause(150);
  }
  if (!linked()) {
    return { error: '未确认右侧只关联了这件商品，请核对商品数量和图片。' };
  }
  return { ok: true };
}

function selectMovie(items, product, current) {
  const matches = items.filter(row => row.draft?.itemId === product.itemId);
  if (!matches.length) {
    return { error: '没有这件商品的本机草稿，请先关联正确的成片。' };
  }
  const ready = matches.filter(({ draft }) => draft.checked === true && draft.rights === true &&
    draft.verifiedGroup && draft.name === product.name);
  const selected = matches.find(row => row.key === current);
  const movie = selected || (ready.length === 1 ? ready[0] : null);
  if (!movie && ready.length > 1) {
    return { error: '同款有多条合格成片，请先在左侧选定要用的版本，再确认商品。' };
  }
  if (!movie || !ready.includes(movie)) {
    return { error: '请核对商品名称、同款和使用权，保存本机草稿后再选品。' };
  }
  return { movie: movie.key };
}

function checkDraft(info, product, expected) {
  const draft = info?.draft;
  if (!draft || draft.itemId !== product.itemId || draft.name !== product.name ||
      !draft.shop?.trim() || draft.shop !== expected.shop || draft.revision !== expected.revision ||
      draft.fingerprint !== info.fingerprint || (expected.fingerprint && expected.fingerprint !== info.fingerprint) ||
      draft.checked !== true || draft.rights !== true ||
      !draft.verifiedGroup || info.groups?.length !== 1 || draft.verifiedGroup !== info.groups[0] ||
      (/^[1-9]\d{8,18}$/.test(draft.verifiedGroup) && draft.verifiedGroup !== product.itemId)) {
    throw new Error('商品、同款组、授权或草稿版本不一致，已停止。');
  }
  if (info.status !== '本机初检通过' || info.blockers?.length !== 0 || info.fillOffer?.preview) {
    throw new Error(info.blockers?.[0] || '仅供预览或未通过初检，不能上传。');
  }
  if (expected.form) {
    const offer = info.fillOffer;
    if (offer?.preview !== false || offer.itemId !== product.itemId || offer.name !== product.name ||
        offer.shop !== draft.shop || offer.revision !== draft.revision || offer.preview !== expected.form.preview ||
        offer.title !== draft.title || offer.description !== draft.description ||
        expected.form.title !== draft.title || expected.form.description !== draft.description ||
        !info.formEligible || !info.importAuthorized) {
      throw new Error('成片、文案或商品已变化，请重新选品。');
    }
  } else if (info.status !== '本机初检通过' || info.blockers?.length !== 0 || info.issues?.length !== 0) {
    throw new Error(info.issues?.[0] || info.blockers?.[0] || '成片尚未通过送审前检查。');
  }
  if (!draft.title?.trim() || !draft.description?.trim() || draft.title.length > 30 ||
      draft.description.length > 1000) {
    throw new Error('请补齐标题和正文并保存草稿。');
  }
  return draft;
}

async function prepareUpload(context, dependencies = {}) {
  const { movie, product, expected, stage, frame, remote, report } = context;
  const get = dependencies.fetch || fetch;
  const save = dependencies.reserve || reserve;
  const validContext = () => !stage.isDestroyed() && isStage(stage.getURL()) &&
    new URL(stage.getURL()).searchParams.get('movie') === movie &&
    !remote.isDestroyed() && isPublisher(remote.getURL()) && !frame.detached && isForm(frame.url);
  const check = () => {
    if (!validContext()) {
      throw new Error('光合页面或当前成片已改变，请核对状态。');
    }
  };
  const request = async suffix => {
    check();
    const response = await get(localOrigin + '/guanghe/' + movie + suffix, {
      redirect: 'error', signal: AbortSignal.timeout(30000),
    });
    if (!response.ok) {
      throw new Error('本机成片或草稿读取失败。');
    }
    return response;
  };
  const verify = async () => checkDraft(await (await request('')).json(), product, expected);
  let reserved = false;
  try {
    if (!/^[a-f0-9]{32}$/.test(movie) || !/^[1-9]\d{0,18}$/.test(product.itemId)) {
      throw new Error('成片或商品编号不正确。');
    }
    report('正在核对商品和成片…');
    const draft = await verify();
    const adapter = await fs.readFile(path.join(__dirname, 'trial-form.js'), 'utf8');
    const fields = { itemId: product.itemId, product: product.name, image: product.image,
      movieKey: movie + '-' + draft.fingerprint,
      title: draft.title.trim(), description: draft.description.trim() };
    const call = async (step, data = '') => {
      check();
      const args = JSON.stringify([step, fields, data]);
      const script = '(' + adapter + ')(...' + args + ')';
      const result = await frame.executeJavaScript(script, true);
      check();
      if (step === 'ready' && result?.rechecked === true) {
        return { message: '已复核原视频、商品、标题和正文，无需重传。请手动选一下音乐，并核对封面和声明，最后由你手动发布。' };
      }
      if (result?.ok !== true) {
        throw new Error(String(result?.error || '光合表单状态不明').slice(0, 125));
      }
    };
    check();
    const association = await frame.executeJavaScript('(' + confirmProduct.toString() + ')(' +
      JSON.stringify(product) + ')');
    if (association?.ok !== true) {
      throw new Error(association?.error || '未确认已选商品。');
    }
    const previous = await call('ready');
    if (previous) {
      return previous;
    }
    const response = await request('/video');
    const size = Number(response.headers.get('content-length'));
    if (!Number.isSafeInteger(size) || size < 1 || size > 32 * 1024 * 1024 ||
        !response.headers.get('content-type')?.startsWith('video/mp4')) {
      throw new Error('自动上传仅支持 32 MB 以内的 MP4。');
    }
    const bytes = Buffer.from(await response.arrayBuffer());
    const digest = createHash('sha256').update(bytes).digest('hex');
    const plan = { ...fields, digest, movie, fingerprint: draft.fingerprint };
    if (bytes.length !== size || !validPlan(plan)) {
      throw new Error('文件大小或文案格式不符合要求。');
    }
    const latest = await verify();
    if (latest.fingerprint !== draft.fingerprint || latest.title !== draft.title ||
        latest.description !== draft.description) {
      throw new Error('成片或文案已更新，请重新核对。');
    }
    const existing = await call('ready');
    if (existing) {
      return existing;
    }
    const folder = path.join(require('./paths.cjs').root, '.runtime');
    await fs.mkdir(folder, { recursive: true });
    check();
    await save(path.join(folder, 'guanghe-upload-' + digest + '.json'), plan);
    reserved = true;
    report('正在上传选定的 MP4，请保持此页面…');
    await call('upload', bytes.toString('base64'));
    report('视频已上传，正在填写并回读标题和正文…');
    await call('write');
    if (!dependencies.reserve) {
      try {
        await rememberUpload(movie, draft, digest);
      } catch {
        return { message: '视频和文案已核对，未保存自动匹配凭据。发布后请按作品 ID 登记，勿重传。' };
      }
    }
    return { message: '已上传视频并回读标题、正文。请手动选一下音乐，并核对封面、声明和商品，最后由你手动发布。' };
  } catch (error) {
    if (error.code === 'EEXIST') {
      return { error: '这个视频已有上传尝试，请核对光合记录，不会重复上传。' };
    }
    const reason = /^[\u4e00-\u9fff]/.test(error.message) ? error.message.slice(0, 125) : '连接或表单异常。';
    return { error: reason + (reserved ? '请核对光合，禁止重传。' : '未上传。') };
  }
}

module.exports = { watchProduct, confirmProduct, selectMovie, checkDraft, prepareUpload };
