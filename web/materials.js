'use strict';

function create(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

async function request(path, body) {
  const upload = body instanceof FormData;
  const headers = { 'X-Local-Edit': '1' };
  if (!upload && body) {
    headers['Content-Type'] = 'application/json';
  }
  let response;
  const timeout = path === '/materials/status' ? 5000 : 60000;
  try {
    response = await fetch(path, {
      method: body ? 'POST' : 'GET', headers, cache: 'no-store',
      body: upload ? body : JSON.stringify(body),
      signal: AbortSignal.timeout(upload ? 300000 : timeout),
    });
  } catch (error) {
    const message = error.name === 'TimeoutError' ? '本机服务响应超时' : '本机服务连接中断';
    throw Object.assign(new Error(message), { offline: true });
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const message = response.status === 404 ? '请双击「启动剪序-素材商品复核.cmd」打开新版服务。' : data.detail;
    const error = new Error(typeof message === 'string' ? message : '请检查复核信息或重新匹配');
    error.status = response.status;
    throw error;
  }
  return response.json();
}

export function mountReview(root) {
  const el = id => root.getElementById(id);
  const text = (id, value) => { el(id).textContent = value; };
  const size = 30;
  const order = ['待补证', '候选不符', 'AI 复核绑定', '待复核', '编号未命中', '编号冲突', '需重审',
    '仅相关', '待补查', '缺品名', '原件异常', '暂缓', '已解除', '自动绑定', '人工绑定'];
  function displayState(item) {
    if (item.last?.actorType !== 'AI') {
      return item.state;
    }
    if (item.state === '人工绑定') {
      return 'AI 复核绑定';
    }
    return item.state === '暂缓' ? item.last.evidence.verdict : item.state;
  }
  let data;
  let row;
  let chosen = '';
  let state = '全部';
  let page = 0;
  let busy = false;
  let allowImport = false;
  let batch;
  let refreshTimer;
  let queue = [];
  const drafts = new Map();
  let recent = false;
  const phases = { queued: '排队中', processing: '正在识别', ready: '索引完成', failed: '识别失败' };

  function cleanFlow() {
    const container = el('cleanSteps');
    container.hidden = !row;
    if (!row) {
      return;
    }
    const info = row.process || {};
    const quality = info.importQuality;
    const invalid = row.state === '原件异常';
    const details = [quality && ('抽查 ' + quality.count + ' 帧，细节偏弱 ' + quality.soft + ' 帧'),
      info.actions?.length && ('动作 · ' + info.actions.join('、'))].filter(Boolean);
    text('analysisDetail', details.join('　'));
    const pending = ['processing', 'queued'].includes(info.indexState);
    const stages = [
      ['原片入库', invalid ? '原件异常' : row.name, invalid ? 'warn' : 'ok'],
      ['画质抽查', quality ? '偏弱 ' + quality.soft + ' / ' + quality.count + ' 帧' : '暂无抽查记录',
        !quality ? '' : quality.soft ? 'warn' : 'ok'],
      ['识别与打标', (phases[info.indexState] || '分类') + ' · ' + row.category,
        info.indexState === 'failed' ? 'warn' : pending ? 'live' : info.indexState === 'ready' ? 'ok' : ''],
      ['匹配商品', pending ? '待识别完成后复核' : displayState(row) + (row.bound ? ' · ' + row.bound :
        ' · ' + row.choices.length + ' 个候选'), row.bound ? 'ok' : 'warn'],
      ['使用权', row.usage || '待核对授权', row.usage ? 'ok' : 'warn'],
    ];
    container.replaceChildren(...stages.map(([name, detail, status], index) => {
      const step = create('div', status, '');
      step.append(create('small', '', '0' + (index + 1) + '  ' + name), create('b', '', detail));
      step.title = name + ' · ' + detail;
      return step;
    }));
  }

  function toggleRecent(enabled) {
    recent = enabled;
    text('queueLabel', recent ? '手动导入' : '素材队列');
    el('recent').setAttribute('aria-pressed', String(recent));
    el('recent').textContent = recent ? '返回全部' : '手动导入';
    el('filter').value = '';
    el('single').checked = false;
    page = 0;
    state = '全部';
  }
  el('recent').onclick = () => {
    toggleRecent(!recent);
    draw();
  };

  function notify(message, error = false) {
    text('notice', message);
    el('notice').classList.toggle('error', error);
  }

  function controls() {
    const disabled = busy || !el('shop').value;
    const position = queue.indexOf(row);
    el('previousClip').disabled = disabled || position < 1;
    el('nextClip').disabled = disabled || position < 0 || position + 1 >= queue.length;
    text('clipPosition', (position + 1) + ' / ' + queue.length);
    const unsent = batch?.items.some(item => item.state === '未发送');
    const uncertain = batch?.items.some(item => item.state === '待核对');
    el('recent').disabled = busy || !data;
    el('sync').disabled = busy;
    el('shop').disabled = busy || !!unsent || !!uncertain;
    el('import').disabled = disabled || !allowImport || !!unsent || !!uncertain;
    el('import').hidden = !allowImport;
    el('batchActions').hidden = !batch;
    el('continueUpload').hidden = !unsent;
    el('continueUpload').disabled = busy || !!uncertain;
    el('checkUpload').disabled = busy;
    el('dismissUpload').disabled = busy;
    el('filter').disabled = busy;
    el('single').disabled = busy;
    el('stats').inert = busy;
    el('rows').inert = busy;
    el('panel').inert = busy;
    const reviewed = el('note').value.trim() && el('by').value.trim();
    el('clear').hidden = !row?.bound;
    el('clear').disabled = !reviewed;
    el('hold').hidden = !!row?.bound;
    el('hold').disabled = !reviewed || row?.state === '暂缓';
    el('bind').disabled = !reviewed || !chosen || !el('check').checked || !!row?.bound ||
      row?.conflict || row?.state === '原件异常' || (row?.ids.length && !row.ids.includes(chosen));
  }

  async function run(task) {
    if (busy) {
      return;
    }
    busy = true;
    controls();
    try {
      await task();
    } catch (error) {
      if (error.offline) {
        notify(error.message + '。请恢复服务后点「重新匹配」，不会自动重传。', true);
      } else {
        notify(error.status ? error.message : '请核对当前操作，暂勿重复提交。', true);
      }
    } finally {
      busy = false;
      controls();
    }
  }

  function renderBatch(current) {
    const report = el('report');
    const counts = new Map();
    const items = current.items.map(item => {
      counts.set(item.state, (counts.get(item.state) || 0) + 1);
      const index = { queued: '排队识别', processing: '识别中', failed: '识别失败', ready: '已建索引' };
      const label = [item.file.name, item.state, index[item.indexState], item.detail];
      const warn = ['失败', '待核对'].includes(item.state) || item.indexState === 'failed';
      return create('div', warn ? 'risk' : '', label.filter(Boolean).join(' · '));
    });
    const summary = [...counts].map(([key, value]) => key + ' ' + value + ' 份').join('　');
    report.replaceChildren(create('strong', '', summary), ...items);
  }

  function watchBatch(current) {
    clearTimeout(refreshTimer);
    if (!current.items.some(item => ['queued', 'processing'].includes(item.indexState))) {
      return;
    }
    refreshTimer = setTimeout(async () => {
      if (batch !== current) {
        return;
      }
      if (busy) {
        watchBatch(current);
        return;
      }
      try {
        const updates = await request('/library/uploads');
        if (batch !== current || busy) {
          if (batch === current) {
            watchBatch(current);
          }
          return;
        }
        const states = new Map(updates.map(item => [item.id, item.indexState]));
        for (const item of current.items) {
          if (states.has(item.id)) {
            item.indexState = states.get(item.id);
          }
        }
        renderBatch(current);
        if (current.items.some(item => ['queued', 'processing'].includes(item.indexState))) {
          watchBatch(current);
        } else {
          await run(async () => {
            await sync();
            await materialUpload.reconcile(current, data.rows);
            renderBatch(current);
          });
        }
      } catch {
        if (batch === current && !busy) {
          notify('识别进度暂不可用，入库回执已保留。请点「仅核对本批」。', true);
        }
      }
    }, 5000);
  }

  async function checkBatch() {
    const current = batch;
    if (!current || current.shop !== el('shop').value) {
      return;
    }
    try {
      const ids = new Set(current.items.map(item => item.id).filter(Boolean));
      await sync(ids);
      await materialUpload.reconcile(current, data.rows);
      renderBatch(current);
      watchBatch(current);
      if (current.items.some(item => item.state === '待核对')) {
        notify('仍有文件没有入库回执，请先核对，未重传。', true);
      }
    } catch (error) {
      const reason = error.status || error.offline ? error.message : '列表刷新失败';
      notify(reason + '。已保留每个文件的结果，请点「仅核对本批」。', true);
    }
  }

  async function sendPending() {
    notify('正在检查本机导入服务…');
    try {
      await materialUpload.send(batch, request, renderBatch);
    } catch (error) {
      notify(error.message + '。未发送的文件已保留，恢复后可继续导入。', true);
      return;
    }
    await checkBatch();
  }

  function drawProducts() {
    const term = el('lookup').value.trim();
    const products = Object.values(data.products);
    const hits = term ? products.filter(p => p.id.includes(term) || p.name.includes(term))
      .map(p => ({ id: p.id, reason: '手动补查' })) : row.choices.slice();
    if (row.bound && !term && !hits.some(c => c.id === row.bound)) {
      hits.unshift({ id: row.bound, reason: '已绑定' });
    }
    text('matches', hits.length + ' 件');
    el('options').replaceChildren(...hits.map(hit => {
      const product = data.products[hit.id];
      const button = create('button', hit.id === (chosen || row.bound) ? 'selected' : '', product.name);
      const reviewed = row.last?.evidence?.candidate === hit.id;
      const warning = reviewed && !row.bound ? displayState(row) + ' · 请核对原片' : hit.risk;
      button.append(create('small', '', product.id + ' · ' + product.updated.slice(0, 10)),
        create('small', warning ? 'risk' : '', warning || hit.reason));
      button.disabled = !!row.bound || row.conflict || (row.ids.length > 0 && !row.ids.includes(hit.id));
      button.onclick = () => {
        chosen = hit.id;
        el('check').checked = false;
        el('note').value = '';
        drawProducts();
        controls();
      };
      return button;
    }));
    if (!hits.length) {
      text('options', '暂无候选。可按编号或品名补查缓存，或在光合批量复核中查询本店后重新匹配。');
    }
    const code = row.bound || chosen;
    text('selection', code ? (row.bound ? '已绑定 ' : '拟绑定 ') + code + ' · ' + data.products[code].name :
      '请先选商品，无法确认时可暂缓');
  }

  function show(next) {
    if (row && row !== next && (chosen || el('note').value || el('lookup').value)) {
      drafts.set(row.id, { token: row.token, chosen, note: el('note').value, lookup: el('lookup').value });
    }
    row = next;
    const saved = row && drafts.get(row.id);
    const draft = saved && saved.token === row.token ? saved : null;
    if (row) {
      drafts.delete(row.id);
    }
    chosen = draft?.chosen && data.products[draft.chosen] ? draft.chosen : '';
    el('check').checked = false;
    el('lookup').value = draft?.lookup || '';
    el('note').value = draft?.note || '';
    cleanFlow();
    el('preview').hidden = !row;
    el('panel').hidden = !row;
    const video = el('player');
    el('still').removeAttribute('src');
    el('still').hidden = !row || row.video;
    video.hidden = !row?.video;
    video.pause();
    video.removeAttribute('src');
    video.removeAttribute('poster');
    video.load();
    if (!row) {
      controls();
      return;
    }
    text('name', row.category + '　' + row.name);
    el('name').title = el('name').textContent;
    if (row.state !== '原件异常') {
      const path = '/library/' + row.id;
      if (row.video) {
        video.poster = path + '/thumb';
        video.src = path + '/media';
      } else {
        el('still').src = path + '/media';
      }
    }
    text('why', displayState(row) + ' · ' + row.reason);
    text('clues', [row.usage || '授权待核对', row.group && '同款组 ' + row.group,
      ...row.ids, ...row.labels].filter(Boolean).join(' · '));
    const last = row.last;
    text('last', last ? [last.updated.slice(0, 16).replace('T', ' '), last.reviewer,
      last.evidence?.verdict || last.action, last.itemId || last.previous || last.evidence?.candidate,
      row.reason === last.note ? '' : last.note].filter(Boolean).join(' · ') : '');
    drawProducts();
    el('options').scrollTop = 0;
    controls();
  }

  function draw(prefer) {
    const q = el('filter').value.trim().toLowerCase();
    const source = recent ? data.rows.filter(item => item.video && item.process?.uploaded)
      .sort((a, b) => (b.process.addedAt || 0) - (a.process.addedAt || 0)) : data.rows;
    const filtered = source.filter(r => !q || [r.name, r.category, r.bound, r.last?.note, ...r.ids, ...r.labels,
      ...r.choices.map(c => c.id)].join(' ').toLowerCase().includes(q));
    const counts = new Map([['全部', filtered.length]]);
    for (const item of filtered) {
      const status = displayState(item);
      counts.set(status, (counts.get(status) || 0) + 1);
    }
    if (!counts.has(state)) {
      state = '全部';
    }
    el('stats').replaceChildren(...['全部', ...order].filter(key => counts.has(key)).map(key => {
      const button = create('button', key === state ? 'selected' : '', key + ' ' + counts.get(key));
      button.onclick = () => {
        page = 0;
        el('single').checked = false;
        state = key;
        draw();
      };
      return button;
    }));
    const singles = filtered.filter(r => r.state === '待复核' && r.choices.filter(c => !c.risk).length === 1);
    text('singleCount', '（' + singles.length + '）');
    const matches = el('single').checked ? singles : filtered.filter(r =>
      state === '全部' || displayState(r) === state);
    queue = matches;
    const pages = Math.max(1, Math.ceil(matches.length / size));
    const position = matches.findIndex(r => r.id === prefer);
    page = position >= 0 ? Math.floor(position / size) : Math.min(page, pages - 1);
    const visible = matches.slice(page * size, (page + 1) * size);
    text('count', matches.length + ' 条');
    text('page', (page + 1) + ' / ' + pages);
    el('prev').disabled = !page;
    el('next').disabled = page === pages - 1;
    const next = matches[position] || visible[0];
    if (next !== row) {
      show(next);
    } else {
      controls();
    }
    el('rows').replaceChildren(...visible.map(item => {
      const button = create('button', item === row ? 'selected' : '', item.category + '　' + item.name);
      button.append(create('small', '', displayState(item) + ' · ' + (item.bound || item.choices.length + ' 个候选')));
      button.onclick = () => {
        if (row !== item) {
          show(item);
          el('rows').querySelector('.selected')?.classList.remove('selected');
          button.classList.add('selected');
        }
      };
      return button;
    }));
    if (!visible.length) {
      text('rows', '没有符合条件的素材');
    }
    el('rows').querySelector('.selected')?.scrollIntoView({ block: 'nearest' });
  }

  async function sync(ids) {
    const shop = el('shop').value;
    const previous = data?.shop === shop ? row?.id : null;
    if (!shop || data?.shop !== shop) {
      show(null);
      drafts.clear();
      queue = [];
      el('rows').replaceChildren();
      el('stats').replaceChildren();
      text('inventory', '');
      data = null;
    }
    if (!shop) {
      notify('请先选定店铺。没有记录时，在光合批量复核中查询本店商品后重新打开。');
      return;
    }
    notify('正在核对本机素材、登记编号和本店商品…');
    data = await request('/materials/sync', { shop });
    data.rows.sort((a, b) => order.indexOf(displayState(a)) - order.indexOf(displayState(b)) ||
      a.category.localeCompare(b.category, 'zh-CN') || a.name.localeCompare(b.name, 'zh-CN', { numeric: true }));
    text('inventory', data.rows.length + ' 条素材 · 本店缓存 ' + Object.keys(data.products).length + ' 件');
    if (ids?.size) {
      toggleRecent([...ids].every(id => data.rows.some(item => item.id === id && item.video && item.process?.uploaded)));
    } else if (!previous && data.rows.some(item => item.video && item.process?.uploaded)) {
      toggleRecent(true);
    }
    draw(ids?.size ? [...ids][0] : previous);
    notify('上次匹配 ' + data.time.slice(11, 19) + '　品名只作线索，请核对原片、包装和规格。');
  }

  function decide(action) {
    run(async () => {
      const id = row.id;
      const result = await request('/materials/' + id + '/decision', {
        shop: data.shop, action, token: row.token, itemId: action === '人工绑定' ? chosen : '',
        checked: el('check').checked, reviewer: el('by').value.trim(), note: el('note').value.trim(),
      });
      chosen = '';
      el('lookup').value = '';
      el('note').value = '';
      drafts.delete(id);
      result.process = row.process;
      data.rows[data.rows.indexOf(row)] = result;
      draw(id);
      notify(result.name + ' · ' + result.state + ' 已保存至本机');
    });
  }

  function step(delta) {
    const index = queue.indexOf(row);
    const next = queue[index + delta];
    if (!busy && index >= 0 && next) {
      draw(next.id);
    }
  }
  el('previousClip').onclick = () => step(-1);
  el('nextClip').onclick = () => step(1);
  document.addEventListener('keydown', event => {
    if (busy || !row || document.querySelector('dialog[open]') || event.defaultPrevented || event.altKey || event.metaKey ||
        event.ctrlKey || event.shiftKey || event.isComposing || el('preview').getClientRects().length === 0) {
      return;
    }
    if (event.composedPath().some(node => node.matches?.('input,textarea,select,video,[contenteditable]'))) {
      return;
    }
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      step(event.key === 'ArrowLeft' ? -1 : 1);
    }
  });
  el('prev').onclick = () => { if (!busy && data) { page -= 1; draw(); } };
  el('next').onclick = () => { if (!busy && data) { page += 1; draw(); } };
  el('shop').onchange = () => run(() => {
    clearTimeout(refreshTimer);
    batch = null;
    el('report').replaceChildren();
    toggleRecent(false);
    el('filter').value = '';
    el('single').checked = false;
    page = 0;
    return sync();
  });
  el('sync').onclick = () => run(() => {
    if (!el('shop').options.length) {
      return initialize();
    }
    return batch ? checkBatch() : sync();
  });
  el('single').onchange = () => {
    if (data) {
      page = 0;
      state = el('single').checked ? '待复核' : '全部';
      draw();
    }
  };
  el('filter').oninput = () => { if (data) { page = 0; draw(); } };
  el('lookup').oninput = () => {
    chosen = '';
    el('check').checked = false;
    drawProducts();
    controls();
  };
  for (const field of ['by', 'note', 'check']) {
    el(field).oninput = controls;
  }
  el('hold').onclick = () => decide('暂缓');
  el('bind').onclick = () => decide('人工绑定');
  el('clear').onclick = () => decide('解除');
  el('import').onclick = () => el('files').click();
  libraryIntake.indexControl(el('import').parentElement);
  el('continueUpload').onclick = () => run(sendPending);
  el('checkUpload').onclick = () => run(checkBatch);
  el('dismissUpload').onclick = () => {
    clearTimeout(refreshTimer);
    batch = null;
    el('report').replaceChildren();
    controls();
  };
  el('files').onchange = () => run(async () => {
    const files = Array.from(el('files').files);
    el('files').value = '';
    if (files.length) {
      batch = materialUpload.select(files, el('shop').value, libraryIntake.batches);
      renderBatch(batch);
      controls();
      await sendPending();
    }
  });
  async function initialize() {
    const info = await request('/materials/status');
    el('editor').hidden = root !== document || !['18733', '18734'].includes(location.port);
    allowImport = info.canImport;
    if (info.shops.length !== 1) {
      el('shop').add(new Option('选择店铺', ''));
    }
    info.shops.forEach(shop => el('shop').add(new Option(shop, shop)));
    await sync();
  }
  root.host?.addEventListener('reviewvisible', () => {
    if (!busy && data && !batch && !el('check').checked && !el('note').value && !chosen) {
      run(() => sync());
    }
  });
  run(initialize);
}

if (document.getElementById('shop') && !document.getElementById('workspaceNav')) {
  mountReview(document);
}
