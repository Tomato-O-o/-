'use strict';

batchReview = (() => {
  const browser = window.jianxuBrowser;
  const storeKey = 'jianxu.review.shop';
  const rows = new Map();
  const text = (id, value) => { el(id).textContent = value; };
  const progress = value => text('batchProgress', value);
  let shop = '';
  let queue;
  let locked = false;
  let stopped = false;
  let wasVisible = false;
  let editingNote = '';
  let initialMovie = '';
  let captureOnly = false;
  const collected = new Map();
  const active = () => document.body.classList.contains('reviewing');
  const selected = () => rows.get(current);
  const stale = row => !row?.token || !record || row.fingerprint !== record.fingerprint ||
    row.revision !== (record.draft?.revision || 0);
  const blocked = () => active() && (stale(selected()) || selected().other);
  const done = row => ['通过', '退回'].includes(row?.state);
  const priority = row => row.choices.some(item => !item.risk);
  const checkedSearch = row => queue.searches.some(entry => entry.term === row.term || row.ids.includes(entry.term));
  const matches = (movie, q) => {
    const row = rows.get(movie.key);
    if (!row) {
      return false;
    }
    const filters = {
      全部成片: true, 有候选: row.choices.length > 0, 多候选: row.choices.length > 1,
      优先核对: priority(row), 仅相关商品: row.choices.length > 0 && !priority(row),
      无候选: !row.choices.length && checkedSearch(row),
      待补查: !row.choices.length && (row.ids.length || row.term) && !checkedSearch(row),
      缺少线索: !row.ids.length && !row.term && !row.choices.length,
      可复核通过: row.token && !row.issues.length && !done(row),
    };
    const filter = el('batchFilter').value;
    return (filters[filter] ?? row.state === filter) && [movie.goal, movie.version, row.term, ...row.ids,
      ...row.choices.flatMap(item => [item.name, item.id])].join(' ').toLowerCase().includes(q);
  };

  function label(movie, button) {
    const row = rows.get(movie.key);
    if (active() && row) {
      const tag = document.createElement('small');
      const queried = checkedSearch(row);
      const match = row.choices.length ? (priority(row) ? row.choices.length + ' 个候选' : '仅相关商品') :
        (row.term || row.ids.length ? (queried ? '无候选' : '待补查') : '缺少线索');
      tag.textContent = [match, row.state, row.issues.length ? '有待核项' : '资料齐全'].join(' · ');
      button.classList.toggle('passed', row.state === '通过');
      button.append(tag);
    }
  }

  function controls() {
    const row = selected();
    const disabled = locked || dirty || blocked();
    el('batchMode').disabled = locked;
    el('inspectShop').hidden = !browser;
    el('inspectShop').disabled = locked || dirty;
    text('inspectShop', document.body.classList.contains('embedded') ? '收起光合' : '打开光合核对店铺');
    el('downloadBatch').disabled = locked || !queue || dirty || (captureOnly && !collected.size);
    el('syncTools').hidden = !browser || (!queue && !captureOnly);
    el('syncBatch').disabled = locked || dirty || !queue || !el('shopConfirmed').checked;
    for (const id of ['batchShop', 'loadBatch', 'makeTerms', 'batchTerms', 'shopConfirmed']) {
      el(id).disabled = locked || dirty;
    }
    el('batchShop').disabled ||= Boolean(editingNote);
    el('loadBatch').disabled ||= Boolean(editingNote);
    if (!active()) {
      return;
    }
    el('fields').disabled = locked || blocked();
    el('reviewPanel').disabled = disabled;
    el('acceptReview').disabled = disabled || done(row) || !row || row.issues.length > 0 || !el('watched').checked;
    el('rejectReview').hidden = done(row);
    el('undoReview').hidden = !done(row);
    el('acceptReview').hidden = done(row);
  }

  function setBusy(value) {
    locked = value;
    controls();
  }

  function selectionChanged() {
    if (!active()) {
      return;
    }
    el('watched').checked = false;
    el('reviewNote').value = '';
    el('lookupItem').value = '';
    editingNote = '';
    text('reviewMessage', '');
    el('matchChoices').replaceChildren();
    el('batchMatches').hidden = true;
    el('reviewPanel').hidden = true;
  }

  function useItem(item, key) {
    if (locked || blocked() || current !== key ||
        (!selected().choices.includes(item) && !queue.products.some(p => p.id === item.id && p.name === item.name))) {
      return;
    }
    if (el('reference').value && !window.confirm('替换本机表单中的商品并清空规格和核对勾选？')) {
      return;
    }
    el('shop').value = shop;
    el('name').value = item.name;
    el('reference').value = item.id;
    el('spec').value = '';
    el('reference').dispatchEvent(new Event('input', { bubbles: true }));
    showProduct({ itemId: item.id, url: 'https://item.taobao.com/item.htm?id=' + item.id });
    el('spec').focus();
    say('候选已填入，请核对商品和规格后保存本机草稿。');
  }

  function draw() {
    if (!active()) {
      return;
    }
    const row = selected();
    el('batchMatches').hidden = !row;
    el('reviewPanel').hidden = !row;
    controls();
    if (!row) {
      return;
    }
    if (!dirty) {
      el('watched').checked = false;
    }
    text('reviewState', row.state);
    const evidence = [...row.ids, row.term].filter(Boolean).join(' · ') || '未提取到商品线索';
    text('matchNote', evidence + ' · ' + row.choices.length + ' 个候选。点选仅填本机表单。');
    const lookup = el('lookupItem').value.trim();
    const choices = lookup ? queue.products.filter(p => p.id.includes(lookup) || p.name.includes(lookup))
      .slice(0, 30).map(item => ({ ...item, reason: '手动补查，请逐项核对' })) : row.choices;
    el('matchChoices').replaceChildren(...choices.map(item => {
      const button = document.createElement('button');
      button.type = 'button';
      button.disabled = blocked() || locked;
      const reason = document.createElement('strong');
      reason.textContent = item.reason + (item.risk ? ' · 注意 ' + item.risk : '');
      const details = document.createElement('small');
      details.textContent = item.id + ' · 查询于 ' + item.updated.slice(5, 16).replace('T', ' ');
      button.append(reason, document.createElement('br'), item.name, details);
      button.onclick = () => useItem(item, row.key);
      return button;
    }));
    if (lookup && !choices.length) {
      text('matchChoices', '本机没有该商品记录，请按编号查询光合。');
    }
    const last = row.last;
    text('lastReview', last ? [last.reviewer, last.decision, last.updated.slice(0, 16).replace('T', ' '),
      last.note].filter(Boolean).join(' · ') : '尚无人工复核记录');
    text('reviewIssues', row.issues.join(' · ') || '本机检查已完成，请逐项复核后再决定。');
    if (stale(row)) {
      text('reviewMessage', '资料已变化，请重新读取队列。');
    }
    if (!row.other && !record?.draft && !dirty) {
      el('shop').value = shop;
    }
    controls();
  }

  function summary() {
    const list = [...rows.values()];
    const count = fn => list.filter(fn).length;
    text('batchSummary', shop + ' · ' + list.length + ' 条成片 · ' + queue.productCount + ' 件商品 · ' +
      count(priority) + ' 条优先核对 · ' + count(r => r.choices.length && !priority(r)) +
      ' 条仅相关 · ' + count(r => r.state === '通过') +
      ' 条通过 · ' + count(r => r.state === '退回') + ' 条退回');
  }

  function generateTerms() {
    const terms = new Set();
    for (const row of rows.values()) {
      for (const term of [...row.ids, row.term]) {
        if (term) {
          terms.add(term);
        }
      }
    }
    el('batchTerms').value = [...terms].slice(0, 30).join('，');
  }

  async function fetchQueue() {
    const list = await api('list');
    const result = await api('batch/queue?shop=' + encodeURIComponent(shop));
    movies = list;
    rows.clear();
    queue = result;
    for (const row of result.rows) {
      rows.set(row.key, row);
    }
    summary();
    drawList();
  }

  function clearQueue() {
    rows.clear();
    queue = null;
    text('batchSummary', '');
    el('shopConfirmed').checked = false;
    el('batchProblems').hidden = true;
    document.body.classList.toggle('emptyQueue', active());
    selectionChanged();
    drawList();
    controls();
  }

  async function reload() {
    if (locked || dirty) {
      return;
    }
    const name = el('batchShop').value.trim();
    if (!name) {
      progress('先填与光合账号对应的店铺名称。');
      return;
    }
    if (captureOnly) {
      shop = name;
      queue = { version: 0 };
      controls();
      progress('已选择「' + name + '」。填写关键词查询，完成后可导出本店查询结果。');
      return;
    }
    setBusy(true);
    clearQueue();
    shop = name;
    progress('正在核对成片、来源、草稿和本店候选…');
    try {
      await fetchQueue();
      document.body.classList.remove('emptyQueue');
      localStorage.setItem(storeKey, shop);
      generateTerms();
      const first = movies.find(movie => matches(movie, '')) || movies[0];
      if (first) {
        await openMovie(rows.has(current) ? current : first.key);
      }
      progress(browser ? '本店查询只读取可见搜索结果，候选不代表同款。' :
        '可复核已缓存的本店商品。实时查店请使用剪序光合桌面版。');
    } catch (error) {
      clearQueue();
      progress(error.message);
    } finally {
      setBusy(false);
      draw();
    }
  }

  async function setPane(visible) {
    if (browser) {
      const result = await browser.action(visible ? 'show' : 'hide');
      if (result.error) {
        throw new Error(result.error);
      }
      document.body.classList.toggle('embedded', visible);
    }
  }

  async function toggle() {
    if (locked || saving || dirty || editingNote) {
      say('请先保存本机草稿或处理复核意见。', true);
      return;
    }
    const enter = !active();
    if (enter) {
      wasVisible = document.body.classList.contains('embedded');
      initialMovie = current;
    }
    setBusy(true);
    try {
      await setPane(!enter && wasVisible);
    } finally {
      setBusy(false);
    }
    document.body.classList.toggle('reviewing', enter);
    el('batchMode').setAttribute('aria-pressed', String(enter));
    text('batchMode', enter ? '返回单条' : '批量复核');
    el('batchTools').hidden = !enter;
    el('batchFilter').hidden = !enter;
    el('query').value = '';
    el('batchFilter').selectedIndex = 0;
    el('shop').readOnly = enter;
    captureOnly = false;
    collected.clear();
    text('downloadBatch', '导出复核单');
    el('makeTerms').hidden = false;
    clearQueue();
    if (enter) {
      setBusy(true);
      const stored = localStorage.getItem(storeKey);
      let info;
      try {
        info = await api('batch/status');
      } catch {
        setBusy(false);
        if (!browser) {
          progress('请打开「启动剪序-光合批量复核.cmd」读取队列。');
          return;
        }
        captureOnly = true;
        el('makeTerms').hidden = true;
        text('downloadBatch', '导出本店查询结果');
        controls();
        progress('旧版服务仅支持查询。填写店名、点读取队列，再填入查询词。人工复核请打开「启动剪序-光合批量复核.cmd」。');
        return;
      }
      setBusy(false);
      el('batchShop').value = stored || info.lastShop || '';
      if (el('batchShop').value) {
        await reload();
      } else {
        progress('输入店铺名称后读取队列。切换账号时请使用对应的店名。');
        el('batchShop').focus();
      }
    } else {
      el('batchMatches').hidden = true;
      el('reviewPanel').hidden = true;
      if (current || initialMovie) {
        await openMovie(document.body.classList.contains('singleTrial') ? initialMovie : current);
      }
    }
  }

  async function sync() {
    if (!browser || locked || dirty || !queue || !el('shopConfirmed').checked || shop !== el('batchShop').value.trim()) {
      return;
    }
    const terms = [...new Set(el('batchTerms').value.split(/[,，\s、]+/).filter(Boolean))];
    if (!terms.length || terms.length > 30 || terms.some(term => !/^[\u4e00-\u9fffA-Za-z0-9]{2,40}$/.test(term))) {
      progress('一次可查 1 至 30 个关键词或商品 ID，每个 2 至 40 字，逗号分隔。');
      return;
    }
    stopped = false;
    setBusy(true);
    el('stopBatch').hidden = false;
    el('batchProblems').hidden = true;
    const failures = [];
    let succeeded = 0;
    let empty = 0;
    let failure = '';
    let version = queue.version;
    try {
      await setPane(true);
      for (const term of terms) {
        if (stopped) {
          break;
        }
        progress('正在查本店 ' + (succeeded + failures.length + 1) + '/' + terms.length + ' · ' + term);
        const result = await browser.action('search', term);
        if (result.error && !result.error.includes('本店未找到该商品')) {
          failures.push(term + ' · ' + result.error);
          if (!result.error.includes('未确认到精确匹配')) {
            break;
          }
          continue;
        }
        const items = result.list || [];
        if (captureOnly) {
          collected.set(term, { term, items, time: new Date().toISOString() });
        } else {
          const saved = await api('batch/search', { shop, term, items, version });
          version = saved.version;
        }
        succeeded += 1;
        if (!items.length) {
          empty += 1;
        }
      }
    } catch (error) {
      failure = error.message;
    } finally {
      el('stopBatch').hidden = true;
      el('shopConfirmed').checked = false;
      progress('正在合并候选并核对成片…');
      try {
        await setPane(false);
        if (!captureOnly) {
          await fetchQueue();
        }
      } catch (error) {
        clearQueue();
        failure = error.message;
      }
      setBusy(false);
      draw();
    }
    const pending = terms.slice(succeeded + failures.length);
    el('batchProblems').hidden = !failures.length && !pending.length;
    text('batchFailures', [...failures, ...pending.map(term => term + ' · 结果未确认')].join(' / '));
    progress((stopped ? '已停止。' : '') + '已查询 ' + succeeded + '/' + terms.length + ' 个词，其中 ' +
      empty + ' 个无结果。' + (failures.length || pending.length ? '未完成项保留旧记录，请核对。' : '') + failure);
  }

  async function decide(decision) {
    const row = selected();
    const reviewer = el('reviewer').value.trim();
    const note = el('reviewNote').value.trim();
    if (locked || blocked() || dirty || saving) {
      return;
    }
    if (!reviewer || (decision !== '通过' && !note)) {
      text('reviewMessage', '请填写复核人，退回或撤回需写明原因。');
      return;
    }
    const watched = el('watched').checked;
    setBusy(true);
    try {
      const result = await api('batch/' + row.key + '/decision', {
        shop, reviewer, note, decision, watched, token: row.token,
      });
      rows.set(row.key, result);
      editingNote = '';
      el('reviewNote').value = '';
      el('watched').checked = false;
      summary();
      drawList();
      draw();
      text('reviewMessage', '已记录「' + decision + '」，未上传、未发布。');
    } catch (error) {
      text('reviewMessage', error.message);
    } finally {
      setBusy(false);
      draw();
    }
  }

  function download() {
    if (!queue || locked || dirty) {
      return;
    }
    const report = movies.filter(movie => matches(movie, el('query').value.trim().toLowerCase())).map(movie => {
      const row = rows.get(movie.key);
      return { 成片: movie.goal, 编号: movie.key, 来源: movie.version, 候选: row.choices,
        待核项: row.issues, 复核状态: row.state, 最近复核: row.last, 草稿: row.other ? null : movie.draft };
    });
    const content = captureOnly ? { shop, results: [...collected.values()] } :
      { 范围: '本机队列快照，不代表平台审核结果', 店铺: shop,
      导出时间: new Date().toISOString(), 查询记录: queue.searches, 成片: report };
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(content, null, 2)], { type: 'application/json' }));
    a.download = captureOnly ? '剪序-本店查询结果.json' : '本机复核-' + report.length + '条.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  }

  el('batchMode').onclick = () => toggle().catch(error => say(error.message, true));
  el('batchShop').oninput = () => {
    collected.clear();
    clearQueue();
    progress('点击「读取队列」切换到对应店铺。');
  };
  el('batchFilter').onchange = () => {
    drawList();
    if (!locked && !saving && !dirty && !editingNote) {
      const first = movies.find(movie => matches(movie, el('query').value.trim().toLowerCase()));
      if (first && first.key !== current) {
        openMovie(first.key);
      }
    }
  };
  el('lookupItem').oninput = draw;
  el('inspectShop').onclick = async () => {
    const visible = document.body.classList.contains('embedded');
    try {
      await setPane(!visible);
      controls();
    } catch (error) {
      progress(error.message);
    }
  };
  el('loadBatch').onclick = reload;
  el('makeTerms').onclick = generateTerms;
  el('syncBatch').onclick = sync;
  el('stopBatch').onclick = () => { stopped = true; };
  el('shopConfirmed').onchange = controls;
  el('watched').onchange = controls;
  el('reviewNote').oninput = () => {
    editingNote = el('reviewNote').value.trim();
    controls();
  };
  for (const id of ['lookupItem', 'reviewer']) {
    el(id).onkeydown = event => {
      if (event.key === 'Enter') {
        event.preventDefault();
      }
    };
  }
  el('acceptReview').onclick = () => decide('通过');
  el('rejectReview').onclick = () => decide('退回');
  el('undoReview').onclick = () => decide('撤回');
  el('downloadBatch').onclick = download;

  return {
    active, blocked, matches, label, draw, reload, selectionChanged, start: toggle,
    otherShop: draft => active() && draft.shop !== shop,
    busy: () => locked, hasNote: () => Boolean(editingNote),
    draftQuery: () => active() ? '?review_shop=' + encodeURIComponent(shop) : '',
    markDirty: () => {
      if (active()) {
        el('watched').checked = false;
        text('reviewMessage', '草稿未保存，不能复核。');
        controls();
      }
    },
  };
})();
