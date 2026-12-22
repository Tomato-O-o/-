'use strict';

// A preview and its workflow share one selection. Opening a saved result never replaces a draft.
const workspace = (() => {
  const savedKey = 'jianxu.selectedFile';
  let records = [];
  let samples = [];
  let current = null;
  let revision = 0;
  let libraryView;
  let reviewLoading;
  const stamp = item => item.file.replace(/^成片-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2}).*$/, '$2/$3 $4:$5:$6');
  const status = item => item.quality?.status || '待复核';
  const title = item => item.title || item.sources?.[0]?.name || '未命名成片';
  const find = file => records.find(item => item.file === file);
  const control = (label, fn, cls = '') => {
    const node = create('button', cls, label);
    node.type = 'button';
    node.onclick = fn;
    return node;
  };
  function choices() {
    for (const id of ['previewPick', 'flowPick']) {
      const select = $(id);
      select.replaceChildren(...records.map(item => new Option(title(item) + '　·　' + stamp(item), item.file)));
      select.value = current?.file || '';
      select.title = current ? title(current) : '';
      select.hidden = !current;
    }
    $('inspectClip').hidden = !current;
    sourceCompare.summary($('usage'), current, $('player'));
  }
  function previewChanged(src) {
    current = src?.startsWith('/output/') ? find(src.slice(8)) : null;
    choices();
  }
  function select(item, mode = 'preview') {
    if (!item) {
      return;
    }
    const showFlow = mode === 'flow' || mode === 'switch';
    if (!showFlow && mode !== 'record') {
      workflowPanel.close();
    }
    preview('/output/' + item.file, status(item));
    $('download').download = status(item) + '-' + item.file;
    localStorage.setItem(savedKey, item.file);
    if (showFlow) {
      workflowPanel.history(item, mode === 'switch');
    } else if (mode === 'preview' && matchMedia('(max-width:940px)').matches) {
      document.querySelector('.center').scrollIntoView({ block: 'start' });
    }
  }
  function saved(job, name) {
    revision += 1;
    const item = { file: job.file, sources: job.timing?.sources || [],
      title: name, quality: job.timing?.quality };
    records = [item, ...records.filter(entry => entry.file !== job.file)];
    current = item;
    localStorage.setItem(savedKey, item.file);
    $('previewLabel').textContent = status(item);
    choices();
    const turn = revision;
    request('/history').then(list => {
      if (turn === revision && current === item && list.some(row => row.file === item.file)) {
        records = list;
        current = find(item.file);
        choices();
      }
    }).catch(() => notify('成片已保存，稍后打开成片记录刷新列表。'));
  }
  function runExample(sample) {
    const run = control('载入并生成', () => {
      $('dialog').close();
      home();
      busy(() => runFieldExample(sample));
    }, 'primary');
    const cancel = control('返回示范', () => $('dialog').close());
    const actions = create('div', 'row');
    actions.append(cancel, run);
    const note = state.assets.length || $('prompt').value.trim() ?
      '会替换创作台的素材和未保存的分镜，保留已导出的成片。' : '会在成片记录中新增一条视频。';
    dialog('生成示范 · ' + sample.product, create('p', '', sample.goal),
      create('p', '', '使用本机原片和人工标注的分镜，不调用云端。' + note), actions);
  }
  async function refresh() {
    const turn = ++revision;
    const [entries, examples] = await Promise.all([request('/history'), request('/examples/field').catch(() => [])]);
    if (turn !== revision) {
      return false;
    }
    records = entries;
    samples = examples;
    return true;
  }
  function address(hash) {
    if (location.hash !== hash) {
      window.history.pushState(null, '', location.pathname + location.search + hash);
    }
  }
  function leaveLedger() {
    $('ledgerPage').hidden = true;
    document.body.classList.remove('inLedger');
    $('ledgerTab').removeAttribute('aria-current');
  }
  function ledger() {
    hideReview();
    $('player').pause();
    libraryView?.hide();
    recordPage.hide();
    workflowPanel.close();
    address('#ledger');
    $('ledgerPage').hidden = false;
    document.body.classList.add('inLedger');
    $('desk').removeAttribute('aria-current');
    $('ledgerTab').setAttribute('aria-current', 'page');
    document.title = '上架与审核 · 剪序';
    listingLedger.load();
  }
  function showRecord(file) {
    if ($('history').disabled) {
      notify('请等待当前任务完成再查看成片。');
      return;
    }
    recordPage.focusRecord();
    return history(undefined, true, file);
  }
  function hideReview() {
    leaveLedger();
    const page = $('reviewPage');
    if (!page.hidden) {
      page.shadowRoot?.getElementById('player')?.pause();
      page.hidden = true;
      document.body.classList.remove('inReview');
      $('reviewTab').removeAttribute('aria-current');
    }
  }

  async function loadReview(page) {
    // Reuse the standalone form without sharing IDs, CSS, or the editor's upload queue.
    const root = page.shadowRoot || page.attachShadow({ mode: 'open' });
    root.replaceChildren(create('p', 'reviewLoading', '正在加载商品复核…'));
    try {
      const [response, client] = await Promise.all([
        fetch('/web/materials.html', { cache: 'no-store', redirect: 'error' }),
        import('/web/materials.js'),
      ]);
      if (!response.ok) {
        throw new Error('无法读取复核页面');
      }
      const template = new DOMParser().parseFromString(await response.text(), 'text/html');
      const style = document.createElement('link');
      style.rel = 'stylesheet';
      style.href = '/web/materials.css';
      const styled = new Promise((resolve, reject) => {
        style.onload = resolve;
        style.onerror = reject;
      });
      root.append(style);
      await styled;
      const shell = create('div', 'reviewShell');
      shell.append(...template.body.children);
      root.replaceChildren(style, shell);
      client.mountReview(root);
    } catch {
      reviewLoading = null;
      const retry = create('button', '', '商品复核加载失败，点击重试');
      retry.onclick = () => { reviewLoading = loadReview(page); };
      root.replaceChildren(retry);
    }
  }

  function review() {
    leaveLedger();
    const page = $('reviewPage');
    if (!page.hidden) {
      return;
    }
    $('player').pause();
    libraryView?.hide();
    recordPage.hide();
    workflowPanel.close();
    address('#review');
    page.hidden = false;
    document.body.classList.add('inReview');
    $('desk').removeAttribute('aria-current');
    $('reviewTab').setAttribute('aria-current', 'page');
    document.title = '素材清洗 · 剪序';
    reviewLoading ||= loadReview(page);
    reviewLoading.then(() => page.dispatchEvent(new Event('reviewvisible')));
  }
  function library() {
    if (libraryView?.visible()) {
      return;
    }
    hideReview();
    workflowPanel.close();
    recordPage.hide();
    address('#library');
    libraryView ||= createLibraryPage();
    libraryView.show();
  }
  function home() {
    hideReview();
    libraryView?.hide();
    recordPage.hide();
    workflowPanel.close();
    address('');
    if (matchMedia('(max-width:940px)').matches) {
      window.scrollTo(0, 0);
    }
  }
  function enterFlow() {
    const fromLedger = !$('ledgerPage').hidden;
    const fromReview = !$('reviewPage').hidden;
    hideReview();
    const fromRecords = recordPage.visible();
    const fromLibrary = Boolean(libraryView?.visible());
    libraryView?.hide();
    recordPage.hide();
    if (location.hash !== '#workflow') {
      const origin = { fromRecords, fromLibrary, fromReview, fromLedger };
      window.history.pushState(origin, '', location.pathname + location.search + '#workflow');
    }
    const previous = window.history.state;
    const label = previous?.fromLedger ? '返回上架与审核' : previous?.fromReview ? '返回素材清洗' : previous?.fromLibrary ?
      '返回素材库' : previous?.fromRecords ? '返回成片记录' : '返回创作台';
    $('flowClose').title = label;
    $('flowClose').setAttribute('aria-label', label);
    document.title = '工作流 · 剪序';
  }
  function exitFlow() {
    const previous = window.history.state;
    if ((previous?.fromRecords || previous?.fromLibrary || previous?.fromReview || previous?.fromLedger) &&
        location.hash === '#workflow') {
      window.history.back();
    } else {
      home();
    }
  }
  async function history(mode, reload = true, targetFile = '') {
    hideReview();
    libraryView?.hide();
    workflowPanel.close();
    address('#records');
    recordPage.show(mode);
    if (!reload) {
      recordPage.render(records, samples);
      return;
    }
    recordPage.loading();
    try {
      if (await refresh() && recordPage.visible()) {
        if (targetFile) {
          const item = find(targetFile);
          if (item) {
            select(item, 'record');
          } else {
            notify('这条成片已移出当前列表，请刷新核对。');
          }
        }
        recordPage.render(records, samples);
      }
    } catch (error) {
      if (recordPage.visible()) {
        recordPage.error();
      }
    }
  }
  function route() {
    if (location.hash === '#ledger') {
      ledger();
    } else if (location.hash === '#review') {
      review();
    } else if (location.hash === '#library') {
      library();
    } else if (location.hash === '#records' && !$('history').disabled) {
      history();
    } else if (location.hash === '#records' && state.sample && !localStorage.getItem('activeJob')) {
      history(undefined, !records.length);
    } else if (location.hash === '#workflow') {
      workflowPanel.showSelected();
    } else {
      hideReview();
      libraryView?.hide();
      recordPage.hide();
      workflowPanel.close();
    }
  }
  async function restore() {
    try {
      if (await refresh()) {
        const params = new URLSearchParams(location.search);
        const compareId = params.get('compare');
        const originalsId = params.get('originals');
        const recordId = originalsId || params.get('record');
        const target = compareId || recordId;
        const requested = /^[a-f0-9]{32}$/.test(target || '') ?
          records.find(item => item.file.endsWith('-' + target + '.mp4')) : null;
        select(requested || find(localStorage.getItem(savedKey)) || records[0], 'restore');
        if (requested && compareId) {
          sourceCompare.open(requested);
        } else if (requested && recordId) {
          recordPage.focusRecord();
          if (originalsId) {
            originalLog.open(requested);
            params.delete('originals');
          }
          params.delete('record');
          const query = params.toString();
          window.history.replaceState(window.history.state, '', location.pathname +
            (query ? '?' + query : '') + '#records');
        } else if (target) {
          notify('找不到对应的成片，请在成片记录中重新选择。');
        }
      }
    } catch (error) {
      notify('暂时无法读取上次的成片，可在成片记录中重试。');
    }
  }
  function init() {
    recordPage.init({
      select: item => select(item, 'record'),
      current: () => current?.file,
      flow: item => select(item, 'flow'),
      sample: runExample,
      reload: () => history(),
    });
    listingLedger.init(showRecord);
    $('ledgerTab').onclick = ledger;
    $('recordsDetails').onclick = () => {
      const expanded = $('recordsPage').classList.toggle('showDetails');
      $('recordsDetails').textContent = expanded ? '收起详情' : '展开详情';
      $('recordsDetails').setAttribute('aria-expanded', String(expanded));
    };
    $('desk').onclick = home;
    $('shelf').onclick = library;
    $('reviewTab').onclick = review;
    $('libraryReview').onclick = review;
    $('pickShelf').onclick = library;
    window.addEventListener('hashchange', route);
    $('previewPick').onchange = () => select(find($('previewPick').value));
    $('flowPick').onchange = () => select(find($('flowPick').value), 'switch');
    $('history').onclick = () => history();
    $('seeExamples').onclick = () => history('examples');
    $('inspectClip').onclick = () => workflowPanel.showSelected();
  }
  return { init, restore, home, showRecord, enterFlow, exitFlow, route, previewChanged, saved, current: () => current };
})();
