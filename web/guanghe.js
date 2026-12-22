'use strict';

const el = id => document.getElementById(id);
if (location.port === '18731') {
  document.querySelector('header a[href="/shots/"]')?.remove();
  el('filmShelf')?.remove();
}
const fields = ['shop', 'name', 'spec', 'title', 'description', 'channel', 'declaration'];
const products = new Map();
const positions = ['前段', '中间', '后段'];
let movies = [];
let current = '';
let record = null;
let cover = positions[0];
let dirty = false;
let saving = false;
let changeId = 0;
let loadId = 0;
let batchReview;
const desktopSession = window.jianxuBrowser?.action('session-info') || Promise.resolve({});

function say(message, error = false) {
  el('message').textContent = message;
  el('message').classList.toggle('error', error);
}

async function api(path, payload) {
  const options = { cache: 'no-store', signal: AbortSignal.timeout(path.startsWith('batch/queue') ? 90000 : 20000) };
  if (payload) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json', 'X-Local-Edit': '1' };
    options.body = JSON.stringify(payload);
  }
  let response;
  try {
    response = await fetch('/guanghe/' + path, options);
  } catch {
    throw new Error('连接异常，请刷新核对本机记录，避免重复保存。');
  }
  if (!response.ok) {
    const problem = await response.json();
    throw new Error(typeof problem.detail === 'string' ? problem.detail : '请核对必填项和字数限制');
  }
  return response.json();
}

function showProduct(product) {
  el('product').hidden = !product;
  el('itemLink').textContent = product ? '商品 ' + product.itemId + ' ↗' : '';
  el('itemLink').dataset.id = product?.itemId || '';
  if (product) {
    el('itemLink').href = product.url;
  } else {
    el('itemLink').removeAttribute('href');
  }
  document.dispatchEvent(new Event('jianxu-product-change'));
}

function drawProducts() {
  products.clear();
  el('savedItems').replaceChildren(new Option('复用已存商品', ''));
  const drafts = movies.map(row => row.draft).filter(Boolean);
  const matched = draft => Boolean(draft.verifiedGroup && record?.groups.length === 1 &&
    record.groups[0] === draft.verifiedGroup);
  drafts.sort((a, b) => (Number(matched(b)) - Number(matched(a))) || b.updated.localeCompare(a.updated));
  let found = 0;
  for (const draft of drafts) {
    const id = JSON.stringify([draft.shop, draft.itemId, draft.spec]);
    if (!products.has(id)) {
      products.set(id, draft);
      const label = [draft.shop, draft.name, draft.spec, draft.itemId].join(' · ');
      el('savedItems').add(new Option((matched(draft) ? '同款候选 · ' : '') + label, id));
      if (matched(draft)) {
        found += 1;
      }
    }
  }
  el('matches').textContent = found ? '找到 ' + found + ' 个已核对同款候选，请按店铺和规格选择复用。' : '';
}

function details(container, lines) {
  el(container).replaceChildren(...lines.map(text => {
    const part = document.createElement(container === 'issues' ? 'li' : 'p');
    part.textContent = text;
    return part;
  }));
}

function counts() {
  el('titleCount').textContent = el('title').value.length + '/30';
  el('bodyCount').textContent = el('description').value.length + '/1000';
}

function markDirty() {
  changeId += 1;
  dirty = true;
  el('readyVideo').hidden = true;
  el('manifest').disabled = true;
  details('issues', [...record.blockers, '信息已修改，保存本机草稿后重新检查。']);
  say('有未保存的修改');
  batchReview?.markDirty();
}

function selectCover(position) {
  cover = position;
  for (const button of el('covers').children) {
    const active = button.dataset.position === position;
    button.setAttribute('aria-pressed', String(active));
    if (active) {
      el('coverDownload').href = button.querySelector('img').src;
    }
  }
}

function drawCovers() {
  el('covers').replaceChildren(...positions.map(position => {
    const button = document.createElement('button');
    const img = document.createElement('img');
    img.alt = '';
    img.src = '/guanghe/' + current + '/cover?position=' + encodeURIComponent(position);
    img.onerror = () => {
      button.disabled = true;
      img.alt = '截帧失败';
      if (button.isConnected && cover === position) {
        el('coverDownload').removeAttribute('href');
      }
    };
    button.dataset.position = position;
    button.append(img, position);
    button.onclick = () => {
      if (!saving && position !== cover) {
        selectCover(position);
        markDirty();
      }
    };
    return button;
  }));
  selectCover(record.draft?.cover || positions[0]);
}

function status() {
  details('issues', record.issues.length ? record.issues : ['本地资料齐全，请在光合复核。投稿状态见“上架与审核”。']);
  el('manifest').disabled = !record.draft;
  el('readyVideo').hidden = Boolean(record.issues.length || !record.draft);
  el('readyVideo').href = '/guanghe/' + current + '/video';
  el('readyVideo').download = record.file;
  const label = record.issues.length ? '有待核项' : '资料齐全';
  say(record.draft ? '本地草稿 v' + record.draft.revision + ' · ' + label : '尚未保存，当前仅在本机预览。');
}

function drawList() {
  const q = el('query').value.trim().toLowerCase();
  const rows = movies.filter(row => {
    if (batchReview?.active()) {
      return batchReview.matches(row, q);
    }
    const draft = row.draft || {};
    return (!el('saved').checked || row.draft) &&
      [row.goal, row.version, draft.shop, draft.name, draft.itemId, draft.spec].join(' ').toLowerCase().includes(q);
  });
  el('total').textContent = rows.length + ' 条';
  el('list').replaceChildren(...rows.map(row => {
    const button = document.createElement('button');
    button.setAttribute('aria-pressed', String(row.key === current));
    const stamp = document.createElement('small');
    const time = row.stamp || '';
    stamp.textContent = time.slice(4, 6) + '/' + time.slice(6, 8) + ' ' + time.slice(9, 11) + ':' +
      time.slice(11, 13) + ':' + time.slice(13) + ' · ' + (row.draft ? '草稿' : row.version);
    button.append((row.goal || row.title || '未命名成片').slice(0, 46), stamp);
    batchReview?.label(row, button);
    if (row.draft && !batchReview?.active()) {
      const item = document.createElement('small');
      item.textContent = row.draft.shop + ' · ' + row.draft.name;
      button.append(item);
    }
    button.onclick = () => {
      if (!saving && !batchReview?.busy() && (row.key !== current || !record) &&
          ((!dirty && !batchReview?.hasNote()) || window.confirm('切换后将放弃未保存的修改，继续吗？'))) {
        openMovie(row.key);
      }
    };
    return button;
  }));
  if (!rows.length) {
    el('list').textContent = '没有匹配的成片';
  }
}

function suggest() {
  const text = record.lines.join(' ').trim();
  el('title').value = (record.lines[0] || el('name').value || '').slice(0, 30);
  el('description').value = text.slice(0, 1000);
  counts();
}

async function openMovie(key) {
  loadId += 1;
  const request = loadId;
  changeId += 1;
  current = key;
  record = null;
  batchReview?.selectionChanged();
  dirty = false;
  el('editor').reset();
  el('fields').disabled = true;
  el('watch').hidden = true;
  el('video').pause();
  showProduct(null);
  say('正在读取成片…');
  drawList();
  try {
    const info = await api(key);
    if (current !== key || request !== loadId) {
      return;
    }
    if (info.draft && batchReview?.otherShop(info.draft)) {
      info.draft = null;
      info.issues = [...info.blockers, '已有其他店铺草稿，请切换到对应店铺。'];
    }
    record = info;
    el('rights').closest('label').hidden = info.importAuthorized === true;
    drawProducts();
    const url = new URL(location.href);
    url.searchParams.set('movie', key);
    history.replaceState(null, '', url);
    el('watch').hidden = false;
    el('video').src = '/guanghe/' + key + '/video';
    el('goal').textContent = info.goal || '未命名成片';
    el('badge').textContent = info.status;
    el('origin').textContent = '原片 · ' + (info.originals.join('、') || '缺少来源');
    el('groups').textContent = '同款组 · ' + (info.groups.join('、') || '尚无登记，不能仅由品名判断同款');
    el('hint').textContent = info.aiHint ? '含配音或生成线索，请按实际使用情况核对 AI 和营销声明。' :
      '请根据实际内容选择，自动剪辑不代替创作者声明。';
    details('notes', [...info.lines, ...info.warnings]);
    drawCovers();
    el('fields').disabled = false;
    const draft = info.draft;
    if (draft) {
      for (const field of fields) {
        el(field).value = draft[field];
      }
      el('reference').value = draft.url;
      showProduct(draft);
      const valid = draft.fingerprint === info.fingerprint;
      el('checked').checked = valid && draft.checked;
      el('rights').checked = valid && draft.rights;
    } else {
      suggest();
    }
    counts();
    status();
    document.dispatchEvent(new Event('jianxu-product-change'));
    batchReview?.draw();
  } catch (error) {
    if (current === key && request === loadId) {
      say(error.message, true);
    }
  }
}

el('editor').oninput = event => {
  if (!el('fields').contains(event.target)) {
    return;
  }
  if (['reference', 'shop', 'name', 'spec', 'channel', 'savedItems'].includes(event.target.id)) {
    el('checked').checked = false;
    el('rights').checked = false;
  }
  if (event.target.id === 'reference') {
    showProduct(null);
  }
  counts();
  markDirty();
};

el('savedItems').onchange = () => {
  const item = products.get(el('savedItems').value);
  if (item) {
    for (const field of ['shop', 'name', 'spec']) {
      el(field).value = item[field];
    }
    el('reference').value = item.url;
    el('checked').checked = false;
    el('rights').checked = false;
    showProduct(item);
    markDirty();
  }
};

el('parse').onclick = async () => {
  const seq = changeId;
  try {
    const result = await api('product', { reference: el('reference').value });
    if (seq === changeId) {
      el('reference').value = result.url;
      showProduct(result);
      say('仅识别了商品 ID，请在光合核对商品和店铺。');
    }
  } catch (error) {
    if (seq === changeId) {
      say(error.message, true);
    }
  }
};

el('suggest').onclick = () => {
  if (!record.lines.length) {
    say('未找到口播，请手填标题和描述。', true);
  } else if ((!el('title').value && !el('description').value) || window.confirm('用原口播替换当前标题和描述？')) {
    suggest();
    markDirty();
  }
};

el('editor').onsubmit = async event => {
  event.preventDefault();
  if (saving || !record || batchReview?.busy() || batchReview?.blocked()) {
    return;
  }
  const data = Object.fromEntries(fields.map(id => [id, el(id).value.trim()]));
  Object.assign(data, {
    reference: el('reference').value.trim(), revision: record.draft?.revision || 0,
    fingerprint: record.fingerprint, checked: el('checked').checked, rights: record.importAuthorized === true || el('rights').checked, cover,
  });
  const fillAfterSave = event.submitter === el('saveAndFill') && !el('saveAndFill').hidden;
  if (fillAfterSave && (!data.checked || !data.rights || !data.title || !data.description ||
      data.channel === '待确认' || data.declaration === '待确认')) {
    say(data.rights ? '请核对同款，并补齐标题、正文、频道和声明。' : '请先核对使用权。', true);
    return;
  }
  let saved = false;
  saving = true;
  changeId += 1;
  el('fields').disabled = true;
  say('正在核对并保存…');
  try {
    const result = await api(current + '/draft' + (batchReview?.draftQuery() || ''), data);
    record.draft = result.draft;
    record.issues = result.issues;
    movies.find(row => row.key === current).draft = result.draft;
    el('reference').value = result.draft.url;
    showProduct(result.draft);
    dirty = false;
    drawProducts();
    drawList();
    status();
    saved = true;
    if (batchReview?.active()) {
      await batchReview.reload();
    }
  } catch (error) {
    say(error.message, true);
  } finally {
    saving = false;
    el('fields').disabled = Boolean(batchReview?.blocked());
  }
  if (saved && fillAfterSave) {
    el('editor').dispatchEvent(new Event('jianxu-fill-saved'));
  }
};

el('manifest').onclick = () => {
  const draft = record.draft;
  if (!draft || dirty) {
    return;
  }
  const content = {
    状态: '本机核对单，未上传、未发布', 待核项: record.issues, 视频: record.file,
    店铺: draft.shop, 商品ID: draft.itemId, 链接: draft.url, 商品: draft.name, 规格: draft.spec,
    标题: draft.title, 正文: draft.description, 频道: draft.channel, 声明: draft.declaration,
    封面: draft.cover, 同款组: record.groups, 草稿版本: draft.revision, 保存时间: draft.updated,
  };
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(content, null, 2)], { type: 'application/json' }));
  a.download = '未发布-' + draft.itemId + '-' + current.slice(0, 8) + '.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
};

for (const button of document.querySelectorAll('[data-copy]')) {
  button.onclick = async () => {
    const field = el(button.dataset.copy);
    const text = field.dataset.id || field.value;
    if (!text) {
      say('没有可复制的内容', true);
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      say('已复制到剪贴板');
    } catch {
      say('浏览器未允许复制，请手动选取。', true);
    }
  };
}

el('saved').onchange = drawList;
el('query').oninput = drawList;
window.addEventListener('beforeunload', event => {
  if (dirty || saving || batchReview?.hasNote() || batchReview?.busy()) {
    event.preventDefault();
    event.returnValue = true;
  }
});

async function init() {
  try {
    if ((await desktopSession).assist) {
      return;
    }
    movies = await api('list');
    drawProducts();
    drawList();
    const trial = await window.jianxuBrowser?.action('trial-info');
    const key = trial?.movie || new URLSearchParams(location.search).get('movie') || movies[0]?.key;
    if (new URLSearchParams(location.search).has('review') && batchReview) {
      await batchReview.start();
    } else if (key && movies.some(row => row.key === key)) {
      await openMovie(key);
    } else {
      say(key ? '成片不存在，请重新选择' : '请先从创作台导出一份成片。', true);
    }
  } catch (error) {
    say(error.message, true);
  }
}
document.addEventListener('DOMContentLoaded', init, { once: true });
