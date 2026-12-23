'use strict';

import { forgetUpload, loadUpload, saveUpload, withUploadLock } from './material-journal.js';
import { classify, currentProgress, queues, recentWindow, splitClips } from './material-triage.js';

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
  const order = [
    '待补证', '候选不符', 'AI 复核绑定', '待复核', '商品冲突', '编号未命中', '编号冲突', '需重审',
    '仅相关', '待补查', '有文字待核品名', '看画面核品名', '缺品名', '原件异常', '识别失败', '状态待核', '暂缓', '已解除',
    '自动绑定', '人工绑定', '识别中', '排队中',
  ];
  const displayState = item => classify(item).status;
  let data;
  let row;
  let chosen = '';
  let state = '全部';
  let detailFilter = '';
  let latest = false;
  let indexStatus;
  let progressCheck;
  let clipVersion = 0;
  let clipPreference;
  let page = 0;
  let busy = false;
  let allowImport = false;
  let batch;
  let batchPhase = '';
  let restoring = false;
  let filePage = 0;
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
    text('inspectionState', invalid ? '原件异常' : phases[info.indexState] || '暂无识别记录');
    el('inspectionState').classList.toggle('risk', invalid || info.indexState === 'failed');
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
    latest = false;
    detailFilter = '';
    text('queueLabel', recent ? '手动导入' : '素材队列');
    el('recent').setAttribute('aria-pressed', String(recent));
    el('recent').textContent = recent ? '返回全部' : '仅看导入';
    el('filter').value = '';
    el('single').checked = false;
    page = 0;
    state = '全部';
  }
  el('recent').onclick = () => {
    toggleRecent(!recent);
    draw();
  };
  el('latest').onclick = () => {
    latest = !latest;
    page = 0;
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
    const missing = item => materialUpload.needsSource(item) && !item.handle;
    const reconnect = batch?.items.some(missing);
    const blocked = batch?.items.some(item => item.state === '未发送' && missing(item));
    el('recent').disabled = busy || !data;
    el('latest').disabled = busy || !data;
    el('sync').disabled = busy;
    el('shop').disabled = busy || !!unsent || !!uncertain;
    el('import').disabled = disabled || !allowImport || !!unsent || !!uncertain || restoring;
    el('import').hidden = !allowImport;
    el('pickFallback').disabled = disabled || !allowImport || restoring;
    el('batchActions').hidden = !batch || busy;
    if (busy || !batch) {
      el('discardPrompt').hidden = true;
    }
    el('reconnectUpload').hidden = !reconnect;
    el('skipUncertain').hidden = !unsent || !uncertain || !!blocked || !batch?.checked;
    el('continueUpload').hidden = !unsent || !!uncertain || !!blocked;
    el('continueUpload').disabled = busy || !!uncertain || !!blocked;
    el('checkUpload').classList.toggle('priority', !!uncertain);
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

  const number = new Intl.NumberFormat('zh-CN');
  const filePageSize = 20;
  const counters = new Map();

  function renderFiles() {
    if (!batch || el('fileDetails').hidden) {
      return;
    }
    const query = el('fileSearch').value.trim().toLowerCase();
    const issuesOnly = el('onlyIssues').checked;
    const matches = batch.items.filter(item => (!issuesOnly || materialUpload.needsAttention(item))
      && (!query || item.file.name.toLowerCase().includes(query)));
    const pages = Math.max(1, Math.ceil(matches.length / filePageSize));
    filePage = Math.min(filePage, pages - 1);
    const start = filePage * filePageSize;
    const visible = matches.slice(start, start + filePageSize);
    text('filePage', `共 ${number.format(matches.length)} 份　${filePage + 1} / ${pages}`);
    el('prevFiles').disabled = !filePage;
    el('nextFiles').disabled = filePage + 1 >= pages;
    const rows = el('fileRows');
    rows.replaceChildren(...visible.map(item => {
      const line = create('div', materialUpload.needsAttention(item) ? 'risk' : '', '');
      const detail = [phases[item.indexState], item.detail].filter(Boolean).join(' · ');
      line.append(create('span', '', item.file.name), create('b', '', item.state),
        create('span', '', detail));
      return line;
    }));
    if (!visible.length) {
      rows.textContent = '没有符合条件的文件';
    }
  }

  function changeFilePage(next) {
    filePage = next;
    el('fileRows').scrollTop = 0;
    renderFiles();
  }

  function showFiles(open, issuesOnly = false) {
    el('fileDetails').hidden = !open;
    el('showFiles').setAttribute('aria-expanded', String(open));
    text('showFiles', open ? '收起明细' : '文件明细');
    el('fileSearch').value = '';
    el('onlyIssues').checked = issuesOnly;
    el('fileRows').replaceChildren();
    changeFilePage(0);
  }

  el('showFiles').onclick = () => showFiles(el('fileDetails').hidden);
  el('showIssues').onclick = () => showFiles(true, true);
  el('fileSearch').oninput = () => changeFilePage(0);
  el('onlyIssues').onchange = () => changeFilePage(0);
  el('prevFiles').onclick = () => changeFilePage(filePage - 1);
  el('nextFiles').onclick = () => changeFilePage(filePage + 1);

  function resetReport() {
    clearTimeout(refreshTimer);
    batch = null;
    batchPhase = '';
    root.host?.removeAttribute('data-importing');
    root.host?.dispatchEvent(new CustomEvent('importprogress', { detail: '' }));
    el('report').hidden = true;
    el('pauseUpload').hidden = true;
    el('discardPrompt').hidden = true;
    text('currentFile', '');
    el('currentFile').title = '';
    showFiles(false);
  }

  function batchLabel({ counts, received, total, issues }) {
    if (batchPhase === 'sending' && batch.paused) {
      return '完成当前文件后暂停';
    }
    if (batchPhase === 'checking') {
      return '正在检查导入服务';
    }
    if (batchPhase === 'reconciling') {
      return '正在核对本批';
    }
    if (counts.待核对) {
      return '入库回执待核对';
    }
    if (counts.正在导入 || (batchPhase === 'sending' && counts.未发送)) {
      return '正在导入原片';
    }
    if (counts.未发送) {
      return '导入已暂停';
    }
    if (counts.失败) {
      return received ? '部分文件导入失败' : '导入失败';
    }
    if (issues) {
      return '已收到回执，请查看异常';
    }
    return received === total ? '本批已入库' : '等待入库';
  }

  function renderBatch(current) {
    const summary = materialUpload.progress(current);
    const { counts, received, total, percent, issues, indexing } = summary;
    const status = batchLabel(summary);
    const badge = received < total ? percent + '%' : '';
    root.host?.toggleAttribute('data-importing', Boolean(batchPhase));
    root.host?.dispatchEvent(new CustomEvent('importprogress', { detail: badge }));
    const progress = el('batchProgress');
    el('report').hidden = !total;
    el('batchHint').hidden = batchPhase !== 'sending';
    el('pauseUpload').hidden = batchPhase !== 'sending' || !counts.未发送;
    el('pauseUpload').disabled = !!current.paused;
    el('report').classList.toggle('attention', issues > 0);
    if (el('batchStatus').textContent !== status) {
      text('batchStatus', status);
    }
    const pending = indexing ? `${number.format(indexing)} 份待识别或识别中` : '';
    const detail = summary.current || (batchPhase ? '' : pending);
    text('currentFile', detail);
    el('currentFile').title = detail;
    text('batchTotal', number.format(total));
    text('received', number.format(received));
    text('batchPercent', `${percent}%`);
    progress.max = total || 1;
    progress.value = received;
    progress.setAttribute('aria-valuetext', `共 ${total} 份，已入库 ${received} 份，${percent}%`);
    for (const [name, value] of Object.entries(counts)) {
      if (!counters.has(name)) {
        const counter = create('span', '', name);
        counter.append(create('b', '', ''));
        el('batchCounts').append(counter);
        counters.set(name, counter);
      }
      const counter = counters.get(name);
      counter.hidden = !value && name !== '新增' && name !== '已在库';
      counter.lastChild.textContent = number.format(value);
    }
    el('showIssues').hidden = !issues;
    text('showIssues', `查看异常 ${number.format(issues)}`);
    renderFiles();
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

  async function rememberBatch(current) {
    if (current.items.some(item => ['未发送', '待核对'].includes(item.state))) {
      await saveUpload(current);
    } else {
      await forgetUpload(current);
    }
  }

  async function checkBatch() {
    const current = batch;
    if (!current || current.shop !== el('shop').value) {
      return;
    }
    batchPhase = 'reconciling';
    current.checked = false;
    renderBatch(current);
    try {
      const ids = new Set(current.items.map(item => item.id).filter(Boolean));
      await sync(ids);
      await materialUpload.reconcile(current, data.rows);
      await rememberBatch(current);
      current.checked = true;
      watchBatch(current);
      if (current.items.some(item => item.state === '待核对')) {
        notify('仍有文件缺少回执。可核对原片或只继续未发送文件，待核对项不会重传。', true);
      } else if (current.items.some(item => item.state === '未发送')) {
        notify('进度已保存。重新打开本店的「导入与复核」，可从下一份继续导入。');
      }
    } catch (error) {
      const reason = error.message || '列表刷新失败';
      notify(reason + '。已保留每个文件的结果，请点「仅核对本批」。', true);
    } finally {
      batchPhase = '';
      renderBatch(current);
    }
  }

  async function sendPending(skipUncertain = false) {
    if (!batch || !allowImport || batch.shop !== el('shop').value) {
      return;
    }
    batch.paused = false;
    batch.checked = false;
    notify('');
    batchPhase = 'checking';
    renderBatch(batch);
    try {
      await materialUpload.send(batch, request, current => {
        batchPhase = 'sending';
        renderBatch(current);
      }, { save: saveUpload, skipUncertain });
    } catch (error) {
      batchPhase = '';
      renderBatch(batch);
      notify(error.message + '。未发送的文件已保留，恢复后可继续导入。', true);
      return;
    }
    await checkBatch();
  }

  function runUpload(task) {
    return run(async () => {
      try {
        const shop = el('shop').value;
        if (allowImport && shop && (!batch || batch.shop === shop)) {
          await withUploadLock(shop, task);
        }
      } catch (error) {
        notify(error.message || '无法恢复本批，请核对本机记录。', true);
      }
    });
  }

  async function openShop() {
    const shop = el('shop').value;
    restoring = !!shop && allowImport;
    await sync();
    if (!restoring) {
      return;
    }
    try {
      batch = await loadUpload(shop);
      restoring = false;
      if (!batch) {
        return;
      }
      await materialUpload.reconcile(batch, data.rows);
      batch.checked = true;
      renderBatch(batch);
      if (!batch.items.some(item => ['未发送', '待核对'].includes(item.state))) {
        await withUploadLock(shop, () => forgetUpload(batch));
        notify('已核对上次的入库结果，请查看明细。');
        watchBatch(batch);
        return;
      }
      const missing = batch.items.some(item => materialUpload.needsSource(item) && !item.handle);
      const message = missing ? '请重新选择原文件，只会接入本批未完成项。'
        : '请核对进度后继续，已入库的文件会跳过。';
      notify(`已找回上次的导入记录。${message}`);
      watchBatch(batch);
    } catch (error) {
      notify(error.message || '续传记录读取失败，请重新匹配。', true);
    }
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
        if (chosen && chosen !== hit.id) {
          el('note').value = '';
        }
        chosen = hit.id;
        el('check').checked = false;
        drawProducts();
        controls();
      };
      return button;
    }));
    el('options').classList.toggle('empty', !hits.length);
    if (!hits.length) {
      const pending = classify(row).group === '等待识别';
      let message = '暂无候选。可搜索本店缓存中的商品名称或编号。';
      if (term) {
        message = '本店缓存中没有匹配项，试试更短的品名或商品 ID。';
      } else if (pending) {
        message = '识别还没完成，暂时没有候选。可先查看「需人工看」中的视频。';
      }
      text('options', message);
    }
    const code = row.bound || chosen;
    text('selection', code ? (row.bound ? '已绑定 ' : '拟绑定 ') + code + ' · ' + data.products[code].name :
      '请先选商品，无法确认时可暂缓');
  }

  function jumpTo(time, button) {
    const video = el('player');
    video.currentTime = time;
    video.play().catch(() => notify('请在播放器中继续播放。'));
    root.querySelector('main button[aria-current]')?.removeAttribute('aria-current');
    button.setAttribute('aria-current', 'true');
    video.scrollIntoView({ block: 'nearest' });
  }

  function samplePoints() {
    const points = el('samplePoints');
    points.replaceChildren();
    if (!row?.video || !row.usage || row.state === '原件异常') {
      return;
    }
    for (const time of row.process?.times || []) {
      if (Number.isFinite(time) && time >= 0) {
        const button = create('button', '', `${time.toFixed(1)} 秒`);
        button.onclick = () => jumpTo(time, button);
        points.append(button);
      }
    }
    if (points.children.length) {
      points.prepend(create('small', '', '跳到抽查画面'));
    }
  }

  function describeRecognition() {
    const result = classify(row);
    const pending = result.group === '等待识别';
    const title = row.canonical_product || row.category;
    const subject = title && title !== '待确认' && !pending ? title : '';
    text('name', row.name);
    el('name').title = row.name;
    text('recognitionGroup', pending && indexStatus?.paused
      && !indexStatus.running ? '识别已暂停' : result.group);
    el('recognition').dataset.queue = result.group;
    const source = subject && row.canonical_source;
    const message = [subject, source].filter(Boolean).join(' · ');
    text('subject', message || result.status);
    text('why', [message && result.status, result.reason].filter(Boolean).join(' · '));
    el('why').classList.toggle('risk', result.group === '需人工看');
    cleanFlow();
  }

  function renderClips({ segments, cues }) {
    const sections = splitClips(segments);
    sections['口播与文字'] = cues.map(cue => ({
      start: cue.time, text: `${cue.kind} · ${cue.text}`,
    }));
    const names = Object.keys(sections);
    const tabs = create('div', 'clipTabs', '');
    const list = create('div', 'clipList', '');
    text('clipSummary', `待看 ${sections.待看.length} / ${segments.length} 镜`);
    const select = name => {
      for (const tab of tabs.children) {
        tab.setAttribute('aria-pressed', String(tab.dataset.section === name));
      }
      const buttons = sections[name].map(clip => {
        const button = create('button', '', '');
        const end = Number.isFinite(clip.end) ? `–${clip.end.toFixed(1)}` : '';
        button.append(create('b', '', `${clip.start.toFixed(1)}${end} 秒`), create('span', '', clip.text));
        button.onclick = () => jumpTo(clip.start, button);
        return button;
      });
      list.replaceChildren(...buttons);
      if (!buttons.length) {
        const empty = segments.length ? '当前分类没有记录。' : '未保存镜头索引，请直接看原片。';
        list.textContent = name === '口播与文字' ? '暂无可读的口播或画面文字。' : empty;
      }
      list.scrollTop = 0;
    };
    for (const name of names) {
      const tab = create('button', '', `${name} ${sections[name].length}`);
      tab.dataset.section = name;
      tab.onclick = () => select(name);
      tabs.append(tab);
    }
    const hint = create('small', '', '点击跳到原片核对。标签和文字仅供参考。');
    el('clipRows').replaceChildren(tabs, hint, list);
    const preferText = row.state === '缺品名' && cues.length;
    select(preferText ? '口播与文字' : names.find(name => sections[name].length) || names[0]);
  }

  async function readClips() {
    clipVersion += 1;
    const version = clipVersion;
    const item = row;
    const scope = data;
    const panel = el('clipReview');
    text('clipSummary', '');
    el('clipRows').replaceChildren();
    if (panel.hidden || !panel.open || !item || !scope) {
      return;
    }
    const valid = () => version === clipVersion && row === item && data === scope && panel.open;
    text('clipRows', '正在读取已保存的镜头记录…');
    try {
      const result = await request(`/materials/${item.id}/segments`, {
        shop: scope.shop, token: item.token,
      });
      if (valid()) {
        renderClips(result);
      }
    } catch (error) {
      if (valid()) {
        const retry = create('button', '', '重试');
        retry.onclick = readClips;
        el('clipRows').replaceChildren(error.message, retry);
      }
    }
  }
  el('clipReview').querySelector('summary').onclick = () => {
    clipPreference = !el('clipReview').open;
  };
  el('clipReview').ontoggle = readClips;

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
    el('lookup').value = saved?.lookup || '';
    el('note').value = saved?.note || '';
    const detail = el('clipReview');
    detail.hidden = !row?.video || row.process?.indexState !== 'ready'
      || !row.usage || row.state === '原件异常';
    samplePoints();
    const open = clipPreference ?? (row?.state === '缺品名');
    if (!detail.hidden && detail.open !== open) {
      detail.open = open;
      text('clipSummary', '');
      el('clipRows').replaceChildren();
    } else {
      readClips();
    }
    el('preview').scrollTop = 0;
    el('panel').scrollTop = 0;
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
    describeRecognition();
    if (row.state !== '原件异常') {
      const path = '/library/' + row.id;
      if (row.video) {
        video.poster = path + '/thumb';
        video.src = path + '/media';
      } else {
        el('still').src = path + '/media';
      }
    }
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

  const covers = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        const image = entry.target;
        covers.unobserve(image);
        if (image.isConnected) {
          image.src = image.dataset.cover;
        }
      }
    }
  }, { root: el('rows') });

  function queueButton(item) {
    const button = create('button', item === row ? 'selected' : '', '');
    const cover = create('span', 'cover', '');
    if (item.video && item.state !== '原件异常') {
      const image = document.createElement('img');
      image.alt = '';
      image.decoding = 'async';
      image.dataset.cover = `/library/${encodeURIComponent(item.id)}/thumb`;
      image.onerror = () => image.remove();
      cover.append(image);
      covers.observe(image);
    }
    const info = create('span', 'clipInfo', '');
    const title = create('span', '', item.name);
    title.title = item.name;
    const result = classify(item);
    const choice = item.bound || (item.choices.length ? `${item.choices.length} 个候选` : '');
    const subject = item.canonical_product;
    const named = subject && subject !== '待确认' && item.process?.indexState === 'ready';
    const detail = [named && subject, result.status, result.group !== '等待识别' && choice]
      .filter(Boolean).join(' · ');
    button.dataset.queue = result.group;
    info.append(title, create('small', '', detail));
    button.title = `${item.category} · ${item.name} · ${detail}`;
    button.append(cover, info);
    button.onclick = () => {
      if (row !== item) {
        show(item);
        el('rows').querySelector('.selected')?.classList.remove('selected');
        button.classList.add('selected');
      }
    };
    return button;
  }

  function windowFilter(source) {
    const group = recent ? recentWindow(source) : [];
    const control = el('latest');
    control.hidden = !group.length || group.length === source.length;
    if (control.hidden) {
      latest = false;
      return source;
    }
    const stamp = entry => new Date(entry.process.addedAt).toLocaleString('zh-CN', {
      month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
    });
    control.setAttribute('aria-pressed', String(latest));
    control.textContent = `最近入库 · ${number.format(group.length)} 条`;
    const time = create('small', '', `${stamp(group.at(-1))} 至 ${stamp(group[0])}`);
    control.append(time);
    return latest ? group : source;
  }

  function drawFilters(filtered) {
    const totals = new Map([['全部', filtered.length]]);
    const counts = new Map();
    const included = [];
    for (const item of filtered) {
      const { group, status } = classify(item);
      totals.set(group, (totals.get(group) || 0) + 1);
      if (state === '全部' || state === group) {
        included.push(item);
        counts.set(status, (counts.get(status) || 0) + 1);
      }
    }
    const buttons = queues.map(key => {
      const active = key === state;
      const button = create('button', active ? 'selected' : '', key);
      button.dataset.queue = key;
      button.append(create('span', '', number.format(totals.get(key) || 0)));
      button.setAttribute('aria-pressed', String(active));
      button.onclick = () => {
        page = 0;
        el('single').checked = false;
        state = key;
        detailFilter = '';
        draw();
      };
      return button;
    });
    const details = create('select', '', '');
    details.setAttribute('aria-label', '按识别进度或匹配状态细分');
    details.add(new Option('全部细分状态', ''));
    const keys = new Set([...order, ...counts.keys(), detailFilter]);
    for (const key of keys) {
      if (key && (counts.has(key) || key === detailFilter)) {
        details.add(new Option(`${key} · ${number.format(counts.get(key) || 0)}`, key));
      }
    }
    details.value = detailFilter;
    details.onchange = () => {
      detailFilter = details.value;
      page = 0;
      el('single').checked = false;
      draw();
    };
    el('stats').replaceChildren(...buttons, details);
    const singles = included.filter(item => item.state === '待复核'
      && (!item.video || item.process?.indexState === 'ready')
      && item.productMatch?.tier !== '冲突排除'
      && item.choices.filter(candidate => !candidate.risk).length === 1);
    text('singleCount', `（${singles.length}）`);
    if (el('single').checked) {
      return singles;
    }
    return included.filter(item => !detailFilter || displayState(item) === detailFilter);
  }

  function draw(prefer) {
    const q = el('filter').value.trim().toLowerCase();
    const source = recent ? data.rows.filter(item => item.video && item.process?.uploaded)
      .sort((a, b) => (b.process.addedAt || 0) - (a.process.addedAt || 0)) : data.rows;
    const filtered = windowFilter(source).filter(r => !q || [
      r.name, r.category, r.canonical_product, r.bound, r.last?.note, ...r.ids, ...r.labels,
      ...(r.process?.actions || []), ...r.choices.map(c => c.id),
    ].join(' ').toLowerCase().includes(q));
    const matches = drawFilters(filtered);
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
    covers.disconnect();
    el('rows').replaceChildren(...visible.map(queueButton));
    if (!visible.length) {
      text('rows', '没有符合条件的素材');
    }
    el('rows').querySelector('.selected')?.scrollIntoView({ block: 'nearest' });
  }

  function refreshHint(message) {
    text('recognitionNotice', message);
    el('recognitionNotice').hidden = !message;
  }

  function editingReview() {
    return chosen || el('note').value || el('lookup').value || el('check').checked
      || !el('player').paused;
  }

  async function updateGroups(status) {
    const previous = indexStatus;
    indexStatus = status;
    if (row && (previous?.paused !== status.paused || previous?.running !== status.running)) {
      describeRecognition();
    }
    const scope = data;
    if (!allowImport || !scope || busy || progressCheck || !Number.isInteger(scope.version)
      || !Number.isInteger(status.pending) || document.hidden || !el('stats').getClientRects().length) {
      return;
    }
    const waiting = scope.rows.filter(item => item.process?.uploaded && item.video
      && ['queued', 'processing'].includes(item.process.indexState));
    const refreshDeferred = scope.deferred && (scope.deferred !== row || !editingReview());
    if (!waiting.length || (!refreshDeferred && scope.pending === status.pending
      && scope.running === status.running)) {
      return;
    }
    progressCheck = scope;
    const rows = scope.rows;
    const valid = () => scope === data && scope.rows === rows && scope.shop === el('shop').value && !busy;
    const originals = new Map(waiting.map(item => [item.id, item]));
    const changes = new Map();
    let outdated = false;
    const running = new Set();
    try {
      for (let i = 0; i < waiting.length; i += 750) {
        const group = waiting.slice(i, i + 750);
        const result = await request('/materials/recognition', {
          shop: scope.shop, version: scope.version, waiting: group.map(item => item.id),
        });
        if (!valid() || result.shop !== scope.shop || result.version !== scope.version) {
          return;
        }
        for (const item of result.rows) {
          if (currentProgress(originals.get(item.id), item)) {
            changes.set(item.id, item);
          } else {
            outdated = true;
          }
        }
        for (const key of result.running) {
          running.add(key);
        }
      }
      scope.deferred = row && changes.has(row.id) && editingReview() ? row : null;
      if (scope.deferred) {
        changes.delete(row.id);
      }
      scope.pending = status.pending;
      scope.running = status.running;
      let changed = false;
      for (const item of waiting) {
        const phase = running.has(item.id) ? 'processing' : 'queued';
        if (item.process.indexState !== phase) {
          item.process.indexState = phase;
          changed = true;
        }
      }
      if (changed || changes.size) {
        scope.rows = scope.rows.map(item => changes.get(item.id) || item);
        draw(row?.id);
        if (row) {
          describeRecognition();
        }
      }
      const message = outdated ? '识别进度中的复核记录已过期，已保留当前决定。请重新匹配。' : '';
      refreshHint(scope.deferred ? '当前原片有新识别结果。保留播放和填写内容，切换原片后刷新分组。' : message);
    } catch (error) {
      if (valid()) {
        refreshHint('识别状态刷新失败，暂时保留上次分组。请点「重新匹配」。');
        scope.pending = status.pending;
        scope.running = status.running;
      }
    } finally {
      progressCheck = null;
    }
  }

  async function sync(ids) {
    refreshHint('');
    const shop = el('shop').value;
    const shopChanged = data?.shop !== shop;
    const previous = shopChanged ? null : row?.id;
    if (!shop || shopChanged) {
      show(null);
      covers.disconnect();
      drafts.clear();
      queue = [];
      el('rows').replaceChildren();
      el('stats').replaceChildren();
      text('inventory', '');
      data = null;
    }
    if (!shop) {
      notify(root.host && allowImport && el('shop').options.length === 1 ?
        '暂无店铺目录。可到原片库点「仅本机入库」，该方式不支持断点续接。' :
        '请先选定店铺。没有记录时，在光合批量复核中查询本店商品后重新打开。');
      return;
    }
    notify('正在核对本机素材、登记编号和本店商品…');
    const response = await request('/materials/sync', { shop });
    if (response.shop !== shop || el('shop').value !== shop) {
      throw new Error('店铺已变化，请重新匹配');
    }
    data = response;
    data.rows.sort((a, b) => order.indexOf(displayState(a)) - order.indexOf(displayState(b)) ||
      a.category.localeCompare(b.category, 'zh-CN') || a.name.localeCompare(b.name, 'zh-CN', { numeric: true }));
    text('inventory', data.rows.length + ' 条素材 · 本店缓存 ' + Object.keys(data.products).length + ' 件');
    if (ids?.size) {
      toggleRecent([...ids].every(id => data.rows.some(item => item.id === id && item.video && item.process?.uploaded)));
    } else if (shopChanged && data.rows.some(item => item.video && item.process?.uploaded)) {
      toggleRecent(true);
    }
    draw(ids?.size ? [...ids][0] : previous);
    notify('上次匹配 ' + data.time.slice(11, 19) + '　AI 已识别表示有品名线索，同款和规格仍需核对。');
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
      data.rows = data.rows.map(item => item.id === id ? result : item);
      draw(id);
      notify(result.name + ' · ' + result.state + ' 已保存至本机');
    });
  }

  function step(delta) {
    const index = queue.indexOf(row);
    const nextIndex = index + delta;
    const next = queue[nextIndex];
    if (!busy && index >= 0 && next) {
      if (Math.floor(nextIndex / size) !== page) {
        draw(next.id);
        return;
      }
      const button = el('rows').children[nextIndex % size];
      button.click();
      button.scrollIntoView({ block: 'nearest' });
    }
  }
  el('previousClip').onclick = () => step(-1);
  el('nextClip').onclick = () => step(1);
  document.addEventListener('keydown', event => {
    if (busy || !row || document.querySelector('dialog[open]') || event.defaultPrevented || event.altKey || event.metaKey ||
        event.ctrlKey || event.shiftKey || event.isComposing || el('preview').getClientRects().length === 0) {
      return;
    }
    if (event.composedPath().some(node => node instanceof Element
        && node.matches('input,textarea,select,video,[contenteditable],#report'))) {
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
    resetReport();
    toggleRecent(false);
    el('filter').value = '';
    el('single').checked = false;
    page = 0;
    return openShop();
  });
  el('sync').onclick = () => {
    if (batch) {
      return runUpload(checkBatch);
    }
    return run(el('shop').options.length ? openShop : initialize);
  };
  el('single').onchange = () => {
    if (data) {
      page = 0;
      detailFilter = '';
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
  libraryIntake.indexControl(el('indexTools'), updateGroups);
  el('pauseUpload').onclick = () => {
    if (batch && batchPhase === 'sending') {
      batch.paused = true;
      renderBatch(batch);
    }
  };
  el('continueUpload').onclick = () => runUpload(sendPending);
  el('skipUncertain').onclick = () => runUpload(() => sendPending(true));
  el('checkUpload').onclick = () => runUpload(checkBatch);
  async function dismissBatch() {
    await forgetUpload(batch);
    resetReport();
    notify('已清除本批显示，已入库的原片保留在素材库中。');
    controls();
    el('import').focus();
  }
  el('dismissUpload').onclick = () => {
    if (batch?.items.some(item => ['未发送', '待核对'].includes(item.state))) {
      el('discardPrompt').hidden = false;
      el('keepBatch').focus();
      return;
    }
    runUpload(dismissBatch);
  };
  el('keepBatch').onclick = () => {
    el('discardPrompt').hidden = true;
    el('dismissUpload').focus();
  };
  el('discardBatch').onclick = () => runUpload(dismissBatch);

  async function acceptFiles(files, handles = []) {
    if (!files.length || restoring || !allowImport || !el('shop').value) {
      return;
    }
    el('pickFallback').hidden = true;
    if (batch?.items.some(item => ['未发送', '待核对'].includes(item.state))) {
      const linked = materialUpload.reconnect(batch, files, handles);
      if (!linked) {
        notify('没有可唯一确认的原片，请核对文件名、大小和修改时间。未发送任何文件。', true);
        return;
      }
      await saveUpload(batch);
      await checkBatch();
      return;
    }
    const next = materialUpload.select(files, el('shop').value, libraryIntake.batches);
    next.items.forEach((item, i) => { item.handle = handles[i]; });
    await saveUpload(next);
    resetReport();
    batch = next;
    controls();
    await sendPending();
  }

  function chooseFiles() {
    if (!window.showOpenFilePicker) {
      el('files').click();
      return;
    }
    // Open directly in the click handler to retain the browser's user activation.
    const picked = window.showOpenFilePicker({
      multiple: true,
      types: [{ description: '原片', accept: { 'video/*': ['.mp4', '.mov', '.m4v', '.webm'] } }],
    });
    run(async () => {
      try {
        const handles = await picked;
        const files = [];
        for (let i = 0; i < handles.length; i += 32) {
          const part = handles.slice(i, i + 32);
          files.push(...await Promise.all(part.map(handle => handle.getFile())));
        }
        const shop = el('shop').value;
        await withUploadLock(shop, () => acceptFiles(files, handles));
      } catch (error) {
        if (error.name !== 'AbortError') {
          notify(error.message || '原片访问失败，请使用普通选文件方式。', true);
          el('pickFallback').hidden = false;
        }
      }
    });
  }
  el('import').onclick = chooseFiles;
  el('reconnectUpload').onclick = chooseFiles;
  el('pickFallback').onclick = () => el('files').click();
  el('files').onchange = () => {
    const files = Array.from(el('files').files);
    el('files').value = '';
    runUpload(() => acceptFiles(files));
  };
  async function initialize() {
    const info = await request('/materials/status');
    if (location.port === '18731') {
      el('editor').href = '/guanghe?review=1';
      text('editor', '返回批量复核');
    }
    el('editor').hidden = root !== document || !['18731', '18733', '18734'].includes(location.port);
    allowImport = info.canImport;
    if (info.shops.length !== 1) {
      el('shop').add(new Option('选择店铺', ''));
    }
    info.shops.forEach(shop => el('shop').add(new Option(shop, shop)));
    await openShop();
  }
  window.addEventListener('beforeunload', event => {
    if (batchPhase) {
      event.preventDefault();
      event.returnValue = true;
    }
  });
  root.host?.addEventListener('reviewvisible', () => {
    if (!busy && data && !batch && !el('check').checked && !el('note').value && !chosen) {
      run(openShop);
    }
  });
  run(initialize);
}

if (document.getElementById('shop') && !document.getElementById('workspaceNav')) {
  mountReview(document);
}
