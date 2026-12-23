'use strict';

// A preview and its workflow share one selection. Opening a saved result never replaces a draft.
const workspace = (() => {
  const savedKey = 'jianxu.selectedFile';
  let records = [];
  let samples = [];
  let current = null;
  let revision = 0;
  let libraryView;
  const panels = new WeakSet();
  const searches = {
    films: { title: '成片库', script: 'app.js', style: 'app.css' },
    shots: { title: '镜头检索', script: 'desk.js', style: 'style.css' },
  };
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
    if (mode === 'preview') {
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
  function navigation(hash) {
    const materials = ['#review', '#library', '#shots'].includes(hash);
    const films = hash === '#records' || hash === '#films';
    $('materialNav').hidden = !materials;
    $('flowOpen').hidden = materials || films || hash === '#ledger';
    $('backToFilms').hidden = hash !== '#records';
    for (const [id, active] of [['materialHub', materials], ['filmShelf', films], ['shotShelf', hash === '#shots']]) {
      if (active) {
        $(id).setAttribute('aria-current', 'page');
      } else {
        $(id).removeAttribute('aria-current');
      }
    }
  }
  function address(hash) {
    navigation(hash);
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
    leavePanels();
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
  function leavePanels() {
    leaveLedger();
    for (const key of Object.keys(searches)) {
      const host = $(key + 'Page');
      if (!host.hidden) {
        host.hidden = true;
        host.shadowRoot?.querySelectorAll('video').forEach(video => video.pause());
        host.dispatchEvent(new Event('panelhide'));
      }
    }
    document.body.classList.remove('inSearch');
    const page = $('reviewPage');
    if (!page.hidden) {
      page.shadowRoot?.getElementById('player')?.pause();
      page.hidden = true;
      document.body.classList.remove('inReview');
      $('reviewTab').removeAttribute('aria-current');
    }
  }

  function styleSheet(root, href) {
    return new Promise((resolve, reject) => {
      const link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = href;
      link.onload = resolve;
      link.onerror = reject;
      root.append(link);
    });
  }

  // Mount each local tool once. Never navigate away from an active upload or share form IDs.
  async function loadPanel(page, tool, retry = false) {
    const root = page.shadowRoot;
    const waiting = create('p', '', '正在加载' + tool.title + '…');
    waiting.setAttribute('role', 'status');
    root.replaceChildren(waiting);
    const base = page.dataset.base;
    try {
      // The entry page establishes a path-scoped, HTTP-only session before API access.
      const response = await fetch(base + (tool.html || ''), { cache: 'no-store', redirect: 'error' });
      if (!response.ok) {
        throw new Error('无法读取' + tool.title);
      }
      const [html] = await Promise.all([
        response.text(),
        styleSheet(root, base + tool.style),
        tool.shell ? null : styleSheet(root, '/web/search-panel.css'),
      ]);
      const template = new DOMParser().parseFromString(html, 'text/html');
      template.querySelectorAll('script').forEach(script => script.remove());
      const shell = create('div', tool.shell || 'searchShell');
      shell.append(...template.body.children);
      waiting.replaceWith(shell);
      const client = await import(base + tool.script + (retry ? '?retry=' + Date.now() : ''));
      if (tool.shell) {
        client.mountReview(root);
      }
    } catch {
      panels.delete(page);
      const again = control(tool.title + '加载失败，点击重试', () => mount(page, tool, true));
      root.replaceChildren(again);
      if (page === $('filmsPage')) {
        const slot = document.createElement('slot');
        slot.name = 'records';
        root.append(slot);
      }
    }
  }

  function mount(page, tool, retry = false) {
    if (panels.has(page)) {
      page.dispatchEvent(new Event(tool.shell ? 'reviewvisible' : 'panelshow'));
      return;
    }
    if (!page.shadowRoot) {
      const root = page.attachShadow({ mode: 'open' });
      root.addEventListener('play', event => {
        if (page.hidden) {
          event.target.pause();
        }
      }, true);
    }
    panels.add(page);
    void loadPanel(page, tool, retry);
  }

  function search(key, item = '') {
    const page = $(key + 'Page');
    const tool = searches[key];
    if (page.hidden) {
      leavePanels();
      $('player').pause();
      libraryView?.hide();
      recordPage.hide();
      workflowPanel.close();
      document.body.classList.add('inSearch');
      page.hidden = false;
      $('desk').removeAttribute('aria-current');
    }
    page.dataset.item = item;
    navigation('#' + key);
    document.title = tool.title + ' · 剪序';
    mount(page, tool);
  }

  function review() {
    const page = $('reviewPage');
    if (!page.hidden) {
      return;
    }
    leavePanels();
    $('player').pause();
    libraryView?.hide();
    recordPage.hide();
    workflowPanel.close();
    address('#review');
    page.hidden = false;
    document.body.classList.add('inReview');
    $('desk').removeAttribute('aria-current');
    $('reviewTab').setAttribute('aria-current', 'page');
    document.title = '导入与复核 · 剪序';
    mount(page, { title: '素材复核', shell: 'reviewShell', html: 'materials.html',
      style: 'materials.css', script: 'materials.js' });
  }
  function library() {
    if (libraryView?.visible()) {
      return;
    }
    leavePanels();
    workflowPanel.close();
    recordPage.hide();
    address('#library');
    libraryView ||= createLibraryPage();
    libraryView.show();
  }
  function home() {
    leavePanels();
    libraryView?.hide();
    recordPage.hide();
    workflowPanel.close();
    address('');
    if (matchMedia('(max-width:940px)').matches) {
      window.scrollTo(0, 0);
    }
  }
  function enterFlow() {
    navigation('#workflow');
    const fromLedger = !$('ledgerPage').hidden;
    const fromReview = !$('reviewPage').hidden;
    leavePanels();
    const fromRecords = recordPage.visible();
    const fromLibrary = Boolean(libraryView?.visible());
    libraryView?.hide();
    recordPage.hide();
    if (location.hash !== '#workflow') {
      const origin = { fromRecords, fromLibrary, fromReview, fromLedger };
      window.history.pushState(origin, '', location.pathname + location.search + '#workflow');
    }
    const previous = window.history.state;
    const label = previous?.fromLedger ? '返回上架与审核' : previous?.fromReview ? '返回导入与复核' : previous?.fromLibrary ?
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
    leavePanels();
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
    const films = /^#films(?:\?item=([1-9]\d{0,18}))?$/.exec(location.hash);
    if (films) {
      search('films', films[1]);
    } else if (location.hash === '#shots') {
      search('shots');
    } else if (location.hash === '#ledger') {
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
      navigation('');
      leavePanels();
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
    $('materialHub').onclick = review;
    document.addEventListener('click', event => {
      const link = event.target.closest('a[href]');
      if (link?.origin !== location.origin || link.pathname !== '/guanghe' || event.defaultPrevented) {
        return;
      }
      if ($('reviewPage').hasAttribute('data-importing')) {
        event.preventDefault();
        notify('请先在素材页暂停导入，或等本批核对结束后再去选品。');
      } else if (!state.demo && ($('prompt').value.trim() || state.assets.length || state.shots.length) &&
          !window.confirm('进入选品页会关闭当前创作草稿。已导出的成片会保留，继续吗？')) {
        event.preventDefault();
      }
    });
    $('reviewPage').addEventListener('importprogress', event => {
      const badge = $('importBadge');
      badge.textContent = event.detail;
      badge.hidden = !event.detail;
    });
    $('pickShelf').onclick = library;
    window.addEventListener('hashchange', route);
    if (/^#(?:films(?:\?item=[1-9]\d{0,18})?|shots)$/.test(location.hash)) {
      route();
    }
    $('previewPick').onchange = () => select(find($('previewPick').value));
    $('flowPick').onchange = () => select(find($('flowPick').value), 'switch');
    $('history').onclick = () => history();
    $('seeExamples').onclick = () => history('examples');
  }
  return { init, restore, home, showRecord, enterFlow, exitFlow, route, previewChanged, saved, current: () => current };
})();
