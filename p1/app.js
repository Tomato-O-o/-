const host = document.getElementById('filmsPage');
const root = host?.shadowRoot || document;
const base = host ? host.dataset.base.slice(0, -1) : '.';
const integrated = Boolean(host) || location.pathname.startsWith('/films/');
const el = id => root.getElementById(id);
const state = { seq: 0, view: 'pick', filter: 0, products: new Map(), rows: [] };
const groupNames = {
  'sources+workflow': '有流程和来源', sources: '只有来源', none: '无流程和来源', invalid: '附属记录异常',
};

function node(tag, text, className = '') {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;
  return element;
}

function button(label, action, css) {
  const element = node('button', label, css);
  element.addEventListener('click', action);
  return element;
}

function notice(title, detail) {
  const box = node('div', '', 'box');
  box.append(node('h2', title), node('p', detail));
  return box;
}

function failed(error) {
  el('error').hidden = false;
  el('error').querySelector('span').textContent = error.message;
}

async function read(url, body) {
  const response = await fetch(base + url, body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-JX': '1', 'X-Local-Edit': '1' },
    body: JSON.stringify(body),
  } : {});
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败，请检查条件后重试');
  }
  return body ? response.blob() : response.json();
}

function clearResult() {
  state.seq += 1;
  el('error').hidden = true;
  el('media').pause();
  el('media').hidden = true;
  el('media').removeAttribute('src');
  el('media').load();
  if (state.media) {
    URL.revokeObjectURL(state.media);
    state.media = '';
  }
  el('results').replaceChildren();
}

function start() {
  const box = notice('选择商品查看可用成片', '点击商品直接查找，查询不会启动剪辑。');
  if (host) {
    const term = el('term').value.trim().toLowerCase();
    const matches = state.catalog.filter(item => item.name.toLowerCase().includes(term) || String(item.id).includes(term));
    const choices = node('div', '', 'catalogChoices');
    for (const item of matches.slice(0, 6)) {
      const option = button(item.name, () => {
        el('term').value = item.name + ' · ' + item.id;
        void lookup();
      });
      option.title = item.name;
      option.append(node('small', '编号 ' + item.id));
      choices.append(option);
    }
    if (choices.childElementCount) {
      if (term) {
        box.querySelector('h2').textContent = '找到 ' + matches.length + ' 件商品';
      }
      if (matches.length > choices.childElementCount) {
        box.querySelector('p').textContent = '列出前 6 件，点击查找成片。可继续输入商品名称或编号缩小范围。';
      }
      box.append(choices);
    } else if (state.catalog.length) {
      box.replaceChildren(node('h2', '未找到匹配的商品'), node('p', '请换个关键词，或核对商品编号。'));
    } else {
      box.replaceChildren(node('h2', '本店暂无商品'), node('p', '请先核对店铺和本机商品目录。'));
    }
    el('results').replaceChildren(box);
    return;
  }
  box.append(archiveActions());
  el('results').replaceChildren(box);
}

function archiveActions() {
  const actions = node('div', '', 'actions');
  actions.append(button('查看历史盘点', () => {
    stats(0);
    switchView('history');
  }), button('查看初筛保留记录', () => {
    stats(filters.findIndex(([name]) => name === '初筛保留'));
    switchView('history');
  }));
  return actions;
}

function switchView(view) {
  clearTimeout(state.stockTimer);
  el('stockRows').replaceChildren();
  clearResult();
  state.view = view;
  for (const tab of root.querySelectorAll('nav button')) {
    const selected = tab.dataset.view === view;
    tab.classList.toggle('active', selected);
    tab.setAttribute('aria-pressed', String(selected));
    el(tab.dataset.view).hidden = !selected;
  }
  if (view === 'pick') {
    if (state.products.has(el('term').value.trim())) {
      void lookup();
    } else {
      start();
    }
  } else if (view === 'production') {
    void loadStock();
  }
}

function stockCard(row) {
  const box = notice(row.term + ' · ' + row.stage, row.reason);
  if (!row.shots) {
    return box;
  }
  const media = node('video', '');
  media.controls = true;
  media.playsInline = true;
  media.hidden = true;
  const trace = node('div', '', 'mix-trace');
  trace.append(node('strong', row.seconds + ' 秒 · 3:4 · 来源 ' + row.source));
  for (const shot of row.shots) {
    trace.append(node('p', shot.action + '　' + shot.start + ' 秒起，取 ' + shot.seconds +
      ' 秒' + (shot.caption ? '　字幕「' + shot.caption + '」' : '')));
  }
  const body = node('div', '', 'mix-body');
  body.append(media, trace);
  const play = button('播放库存试片', () => {
    for (const other of root.querySelectorAll('video')) {
      if (other !== media) {
        other.pause();
      }
    }
    media.hidden = false;
    media.src = base + '/p1/production/' + row.id + '?' + new URLSearchParams({ shop: state.shop });
    media.play().catch(() => {
      if (box.isConnected && media.error) {
        box.querySelector('p').textContent = '试片播放失败，原片或授权可能已变化，请刷新。';
      }
    });
  }, 'primary');
  box.append(play, body);
  return box;
}

const stockGroups = {
  可预览: ['试片就绪'], 制作中: ['已领取', '执行中', '质检中'], 待排队: ['待排队'],
  等待补料: ['等待补料'], 异常: ['失败', '结果未知', '已失效'],
};

function renderStock(data) {
  const groups = Object.entries(stockGroups).map(([name, stages]) =>
    [name, data.rows.filter(row => stages.includes(row.stage))]);
  state.stockGroup ||= groups.find(([, rows]) => rows.length)?.[0] || '可预览';
  el('stockTitle').textContent = data.enabled ? '后台预生产已开启' : '后台预生产已暂停';
  el('stockStatus').textContent = data.note + '　今日已用 ' + data.used + ' / ' + data.limit +
    '　·　本机制作　·　付费调用 0';
  el('stockToggle').textContent = data.enabled ? '暂停预生产' : '开启预生产';
  el('stockFilters').replaceChildren(...groups.map(([name, rows]) => button(name + ' ' + rows.length, () => {
    state.stockGroup = name;
    renderStock(state.stock);
  }, name === state.stockGroup ? 'primary' : '')));
  const rows = groups.find(([name]) => name === state.stockGroup)[1];
  const signature = state.stockGroup + JSON.stringify(rows);
  if (state.stockSignature !== signature || !el('stockRows').childElementCount) {
    state.stockSignature = signature;
    const previous = new Map([...el('stockRows').children].map(card => [card.dataset.stockId, card]));
    const cards = rows.map(row => {
      const original = previous.get(row.id);
      if (original && original.dataset.stage === row.stage && row.shots) {
        return original;
      }
      const card = stockCard(row);
      card.dataset.stockId = row.id;
      card.dataset.stage = row.stage;
      return card;
    });
    if (!cards.length) {
      cards.push(notice('暂无' + state.stockGroup + '记录', '新素材完成分析后，剪序会重新核对相关主题。'));
    }
    const list = el('stockRows');
    for (const child of [...list.children]) {
      if (!cards.includes(child)) {
        child.remove();
      }
    }
    cards.forEach((card, index) => {
      if (list.children[index] !== card) {
        list.insertBefore(card, list.children[index] || null);
      }
    });
  }
}

async function loadStock(change = false) {
  clearTimeout(state.stockTimer);
  const seq = state.seq;
  const ticket = Symbol();
  state.stockTicket = ticket;
  const current = () => seq === state.seq && state.stockTicket === ticket && state.view === 'production';
  const toggle = el('stockToggle');
  toggle.disabled = true;
  el('stockRefresh').disabled = true;
  try {
    if (change) {
      await read('/p1/production', {
        shop: state.shop, revision: state.stock.revision, enabled: !state.stock.enabled,
        request: crypto.randomUUID().replaceAll('-', ''),
      });
    }
    const data = await read('/p1/production?' + new URLSearchParams({ shop: state.shop }));
    if (!current()) {
      return;
    }
    if (!data.available) {
      throw new Error('请从剪序主程序打开成片库。');
    }
    state.stock = data;
    renderStock(data);
    toggle.disabled = false;
    if (!host?.hidden && (data.enabled || !data.updated)) {
      state.stockTimer = setTimeout(() => loadStock(), 8000);
    }
  } catch (error) {
    if (current()) {
      el('stockTitle').textContent = '预生产状态待核对';
      el('stockStatus').textContent = error.message + ' 请刷新后核对结果。';
      el('stockFilters').replaceChildren();
      el('stockRows').replaceChildren();
    }
  } finally {
    if (current()) {
      el('stockRefresh').disabled = false;
    }
  }
}

async function take(row, params, action, target) {
  const seq = state.seq;
  const control = target;
  control.disabled = true;
  control.dataset.request ||= crypto.randomUUID();
  el('error').hidden = true;
  try {
    const blob = await read('/p1/take', {
      ...params, action, version: row.version, revision: row.revision, facts: row.facts,
      request: control.dataset.request,
    });
    if (seq !== state.seq) {
      return;
    }
    const url = URL.createObjectURL(blob);
    if (action === '导出') {
      const link = node('a', '');
      link.href = url;
      link.download = row.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } else {
      if (state.media) {
        URL.revokeObjectURL(state.media);
      }
      state.media = url;
      el('media').src = url;
      el('media').hidden = false;
      await el('media').play();
      if (action === '领取') {
        control.textContent = '已领取';
      }
    }
  } catch (error) {
    if (seq === state.seq) {
      failed(error);
    }
  } finally {
    control.disabled = false;
  }
}

function combination(params) {
  const box = notice('自动组合试剪 · 3:4', '单独选择主片和搭配镜头。仅本机预览，不受上方历史成片筛选条件限制。');
  const detail = box.querySelector('p');
  const timeline = node('div', '', 'mix-trace');
  const player = node('video', '');
  player.controls = true;
  player.playsInline = true;
  player.hidden = true;
  player.addEventListener('play', () => el('media').pause());
  const seq = state.seq;
  const run = button('自动组合试剪', async () => {
    if (run.disabled || seq !== state.seq) {
      return;
    }
    run.disabled = true;
    player.pause();
    player.hidden = true;
    timeline.replaceChildren();
    detail.textContent = '正在核对主片、搭配动作和原片授权…';
    try {
      const response = await fetch('/assist/combinations', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Local-Edit': '1' },
        body: JSON.stringify({ item: params.item, sources: [] }), signal: AbortSignal.timeout(300000),
      });
      const data = await response.json();
      if (seq !== state.seq || !box.isConnected) {
        return;
      }
      if (!response.ok || !data.available || !data.previewOnly) {
        detail.textContent = data.reason || data.detail || '无法组合，请核对原片。';
        return;
      }
      detail.textContent = data.seconds + ' 秒 · ' + data.note;
      for (const part of data.timeline) {
        timeline.append(node('p', part.role + ' · ' + part.reason + ' · 来源 ' + part.source +
          '　' + part.start + ' 秒起，取 ' + part.seconds + ' 秒'));
      }
      player.src = '/assist/combinations/' + params.item + '?version=' + data.sha;
      player.hidden = false;
      await player.play().catch(() => {
        if (seq === state.seq && player.error) {
          detail.textContent = '试片播放失败，请重新核对来源。';
        }
      });
    } catch (error) {
      detail.textContent = '试剪结果未确认，请稍后重试。' + error.message;
    } finally {
      run.disabled = false;
    }
  }, 'primary');
  const body = node('div', '', 'mix-body');
  body.append(player, timeline);
  box.append(run, body);
  return box;
}

function renderMatches(data, params, expanded = false) {
  const reasons = Object.entries(data.excluded).map(([k, v]) => k + ' ' + v + ' 条').join('　');
  const box = notice('可直接使用 ' + data.total + ' 条', reasons || '没有排除项');
  if (!data.total) {
    box.append(node('p', '初筛保留的记录仍需核实店铺授权和商品相容性。'),
      archiveActions());
  }
  el('results').replaceChildren(box);
  if (integrated) {
    for (const row of data.stock || []) {
      box.before(stockCard(row));
    }
    box.before(combination(params));
  }
  if (data.proof) {
    const proof = data.proof;
    const difference = params.ratio !== proof.ratio ? '（与筛选画幅不同）' : '';
    const kind = proof.relatedItem ? '同名商品试片' :
      (proof.supportCount ? '搭配试剪 · ' + proof.supportCount + ' 个辅助镜头' : '本机试剪');
    const sample = notice(kind + ' · ' + proof.ratio + ' · ' + proof.seconds + ' 秒' + difference, proof.note);
    sample.append(button('播放试剪', () => {
      el('media').src = '/assist/proof/' + params.item + '?version=' + proof.sha;
      el('media').hidden = false;
      el('media').play().catch(() => failed(new Error('请重新核对试剪来源。')));
    }, 'primary'));
    box.before(sample);
  }
  for (const row of data.items.slice(0, expanded ? data.total : 3)) {
    const card = node('article', '');
    const actions = node('div', '', 'actions');
    for (const action of ['预览', '领取', '导出']) {
      actions.append(button(action, event => take(row, params, action, event.currentTarget)));
    }
    card.append(node('h2', row.title), node('p', [row.kind, row.reason, row.ratio,
      row.seconds + ' 秒', '本店领取 ' + row.uses + ' 次', row.version.slice(0, 10)].join('　')), actions);
    el('results').append(card);
  }
  if (data.total > 3 && !expanded) {
    el('results').append(button('展开更多', () => renderMatches(data, params, true)));
  }
}

async function lookup() {
  if (!state.ready || state.view !== 'pick') {
    return;
  }
  clearResult();
  const seq = state.seq;
  const name = el('term').value.trim();
  const item = state.products.get(name);
  const low = el('low').valueAsNumber;
  const high = el('high').valueAsNumber;
  if (!item || !Number.isInteger(low) || !Number.isInteger(high) || low < 5 || high > 60 || low > high) {
    failed(new Error('请选择目录中的商品，时长范围为 5 至 60 整秒。'));
    return;
  }
  const params = { shop: state.shop, item, ratio: el('ratio').value, low, high };
  el('results').textContent = '正在核对成片和使用范围…';
  try {
    const data = await read('/p1/matches?' + new URLSearchParams(params));
    if (integrated && seq === state.seq) {
      if (params.ratio === '3:4') {
        const stock = await read('/p1/production?' + new URLSearchParams({ shop: state.shop, item }));
        data.stock = stock.rows.filter(row => low <= row.seconds && row.seconds <= high).slice(0, 3);
      }
      const response = await fetch('/assist/proof/' + encodeURIComponent(item), { cache: 'no-store' });
      if (response.ok) {
        const proof = await response.json();
        if (proof?.previewOnly && low <= proof.seconds && proof.seconds <= high) {
          data.proof = proof;
        }
      }
    }
    if (seq === state.seq) {
      renderMatches(data, params);
    }
  } catch (error) {
    if (seq === state.seq) {
      el('results').replaceChildren();
      failed(error);
    }
  }
}

function detail(row) {
  const block = node('details', '');
  const line = node('summary', '');
  line.append(node('b', row.title), node('span', row.seconds ? '实测 ' + row.seconds + ' 秒' : '未解码'),
    node('span', row.ratio || '待核'), node('em', row.reasons[0]));
  const body = node('div', '');
  body.append(node('p', row.name), node('p', '内容摘要 ' + row.sha),
    node('p', '版本 ' + row.version.slice(0, 12)),
    node('p', [groupNames[row.group], '旧状态 ' + row.old, row.platform ? '有平台记录' : '未见平台记录'].join('　')),
    node('p', row.reasons.join('、')));
  for (const [i, shot] of row.shots.entries()) {
    const range = shot.start === null || shot.stop === null ? '未记录原片取段' :
      shot.start + ' – ' + shot.stop + ' 毫秒';
    body.append(node('p', [i + 1, shot.name, range, shot.text].join('　')));
  }
  block.append(line, body);
  return block;
}

const filters = [
  ['正式历史', row => row.category !== '测试'],
  ['有流程和来源', row => row.group === 'sources+workflow'],
  ['只有来源', row => row.group === 'sources'],
  ['无流程和来源', row => row.group === 'none'],
  ['有平台记录', row => row.platform],
  ['测试文件', row => row.category === '测试'],
  ['初筛保留', row => row.category === '历史' && row.reasons[0] === '需验证授权范围、内容和选品相容性'],
];

function showHistory() {
  const term = el('query').value.trim().toLowerCase();
  const ratio = el('aspect').value;
  const rows = state.rows.filter(row => (state.filter === 5 || row.category !== '测试')
    && filters[state.filter][1](row) && (!ratio || ratio === row.ratio)
    && JSON.stringify(row).toLowerCase().includes(term));
  el('count').textContent = rows.length + ' 条记录';
  el('rows').replaceChildren(...rows.map(detail));
  if (!rows.length) {
    el('rows').append(notice('没有符合条件的记录', '试试其他筛选条件。'));
  }
}

function stats(index) {
  state.filter = index;
  el('query').value = '';
  el('aspect').value = '';
  el('stats').replaceChildren();
  filters.forEach(([key, check], i) => {
    const card = button(key, () => stats(i), i === index ? 'active' : '');
    const count = state.rows.filter(row => (i === 5 || row.category !== '测试') && check(row)).length;
    card.append(node('strong', count));
    el('stats').append(card);
  });
  showHistory();
}

function openProduct() {
  const item = host ? host.dataset.item : new URLSearchParams(location.search).get('item');
  if (!item) {
    state.routeItem = '';
    return;
  }
  if (item === state.routeItem) {
    return;
  }
  state.routeItem = item;
  const selected = state.catalog.find(row => row.id === item);
  el('term').value = selected ? selected.name + ' · ' + selected.id : '';
  el('ratio').value = '3:4';
  switchView('pick');
  if (!selected) {
    el('results').replaceChildren(notice('当前店铺目录中未找到该商品',
      '请核对店铺及商品编号，再从上方目录选择。'));
  }
}

async function load() {
  clearResult();
  el('search').disabled = true;
  try {
    const catalog = await read('/p1/catalog');
    state.shop = catalog.shop;
    state.catalog = catalog.items;
    el('shop').textContent = catalog.shop + '　·　' + catalog.items.length + ' 件商品';
    const query = '?' + new URLSearchParams({ shop: state.shop });
    const [data, topics] = await Promise.all([read('/p1/films' + query), read('/p1/topics' + query)]);
    state.products.clear();
    el('products').replaceChildren();
    for (const item of catalog.items) {
      const label = item.name + ' · ' + item.id;
      state.products.set(label, item.id);
      state.products.set(item.id, item.id);
      el('products').append(new Option(label, label));
    }
    state.rows = data.items;
    el('stamp').textContent = data.report.unique + ' 份去重历史内容　·　盘点于 '
      + data.report.at.slice(0, 16).replace('T', ' ');
    stats(0);
    el('topicRows').replaceChildren(...topics.map(t => notice(t.title, t.reason)));
    if (!topics.length) {
      el('topicRows').append(notice('等待素材分析', '复验完成后显示主题线索和缺口。'));
    }
    state.ready = true;
    el('search').disabled = false;
    if (host?.dataset.item || (!host && new URLSearchParams(location.search).get('item'))) {
      openProduct();
    } else {
      switchView(state.view);
    }
  } catch (error) {
    state.ready = false;
    failed(error);
  }
}

if (host) {
  const heading = root.querySelector('header');
  heading.prepend(root.querySelector('h1'));
  heading.append(el('stamp'));
}
host?.addEventListener('panelhide', () => clearTimeout(state.stockTimer));
host?.addEventListener('panelshow', () => {
  if (state.ready) {
    openProduct();
    if (state.view === 'production') {
      void loadStock();
    }
  }
});
for (const tab of root.querySelectorAll('nav button')) {
  tab.addEventListener('click', () => {
    if (state.ready && tab.dataset.view !== state.view) {
      switchView(tab.dataset.view);
    }
  });
}
for (const id of ['term', 'low', 'high', 'ratio']) {
  el(id).addEventListener('input', () => {
    if (!state.ready) {
      return;
    }
    clearResult();
    if (host && !state.products.has(el('term').value.trim())) {
      start();
    }
  });
  el(id).addEventListener('change', () => {
    if (!host || state.products.has(el('term').value.trim())) {
      void lookup();
    }
  });
}
el('query').addEventListener('input', showHistory);
el('aspect').addEventListener('change', showHistory);
el('search').addEventListener('click', lookup);
el('stockTab').hidden = !integrated;
el('stockRefresh').addEventListener('click', () => loadStock());
el('stockToggle').addEventListener('click', () => loadStock(true));
el('media').addEventListener('play', () => root.querySelector('.mix-body video')?.pause());
el('retry').addEventListener('click', () => (state.ready ? lookup() : load()));
load();
