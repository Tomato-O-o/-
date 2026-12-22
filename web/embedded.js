'use strict';

if (window.jianxuBrowser) {
  const browserApi = window.jianxuBrowser;
  const output = document.getElementById('browserState');
  const panel = document.getElementById('shopPanel');
  const query = document.getElementById('shopQuery');
  const note = document.getElementById('shopNote');
  const choices = document.getElementById('shopResults');
  const toggle = document.getElementById('toggleBrowser');
  const search = document.getElementById('shopSearch');
  const read = document.getElementById('readShop');
  const readSelected = document.getElementById('readSelected');
  const comparison = document.getElementById('shopComparison');
  let version = 0;
  let picked = [];
  let resetAssist;

  function compareSelection() {
    const local = document.getElementById('itemLink').dataset.id;
    const group = record?.groups.length === 1 ? record.groups[0] : '';
    const lines = [];
    let conflict = false;
    if (picked.length) {
      lines.push('上次读取 · 当前页已勾选 ' + picked.length + ' 件');
      for (const item of picked) {
        lines.push(item.name + ' · ' + item.id);
      }
      if (local && !picked.some(item => item.id === local)) {
        lines.push('本机商品 ' + local + ' 与这些勾选项不同，请核对。');
        conflict = true;
      } else if (local) {
        lines.push('本机商品 ID 在勾选项中，仍需核对规格。');
      }
    }
    if (/^[1-9]\d{8,18}$/.test(group) && (local && local !== group ||
        picked.length && !picked.some(item => item.id === group))) {
      conflict = true;
      lines.push('成片同款组 ' + group + ' 与商品编号有差异，请核对原片。');
    }
    comparison.hidden = !lines.length;
    comparison.textContent = lines.join('\n');
    comparison.classList.toggle('mismatch', conflict);
  }
  document.addEventListener('jianxu-product-change', compareSelection);

  document.body.classList.add('native');
  const portal = document.getElementById('portal');
  portal.textContent = '光合首页';
  portal.onclick = () => {
    resetAssist?.();
    display(true);
    resetItems();
  };
  document.getElementById('desktopBar').hidden = false;
  desktopSession.then(info => {
    if (info.assist) {
      document.title = '选品自动填表 · 剪序';
      document.querySelector('header strong').textContent = '选品自动填表';
      document.querySelector('.lock').textContent = '自动上传 · 手动发布';
      document.getElementById('batchMode').hidden = true;
      document.getElementById('assistPanel').hidden = false;
      const account = document.getElementById('loginTaobao');
      account.textContent = '我的店铺';
      account.title = '使用当前店铺登录，失效时由淘宝提示';
      account.onclick = () => window.open('https://creator.guanghe.taobao.com/page/workspace/tb', '_blank', 'noopener,noreferrer');
      resetAssist = startProductAssist(browserApi, navigate, info.picker, info.generatedFill);
    }
    if (info.hasTray && !info.assist) {
      const hint = document.createElement('small');
      hint.id = 'sessionHint';
      hint.textContent = '关闭窗口会保留登录。完全退出剪序或淘宝登录到期后，可能需要重新验证。';
      document.querySelector('main').prepend(hint);
    }
  }).catch(() => {
    output.textContent = '未能确认托盘状态。';
  });

  function resetItems() {
    version += 1;
    choices.replaceChildren();
    picked = [];
    compareSelection();
    note.textContent = output.textContent === '请在右侧完成淘宝登录或验证'
      ? '请在右侧淘宝页面完成登录，返回光合后再查本店。'
      : '可按商品 ID 或关键词查本店。选择候选只填入本机草稿。';
  }

  function display(on) {
    document.body.classList.toggle('embedded', on);
    panel.hidden = !on;
    toggle.textContent = on ? '收起浏览器' : '内置浏览器';
  }

  async function navigate(action) {
    resetAssist?.();
    display(action !== 'hide');
    resetItems();
    try {
      const result = await browserApi.action(action);
      if (result.error) {
        output.textContent = result.error;
      }
    } catch {
      output.textContent = '浏览器未就绪，请重新打开桌面版';
    }
  }

  function chooseProduct(item, selectedMovie) {
    if (document.getElementById('fields').disabled || location.search !== selectedMovie) {
      note.textContent = '请先选定成片，重新读取商品后再关联。';
      return;
    }
    const reference = document.getElementById('reference');
    if (reference.value && !window.confirm('替换当前草稿的候选商品并清空规格？')) {
      return;
    }
    reference.value = item.id;
    reference.dispatchEvent(new Event('input', { bubbles: true }));
    document.getElementById('name').value = item.name;
    document.getElementById('spec').value = '';
    document.getElementById('savedItems').value = '';
    document.getElementById('parse').click();
    note.textContent = '仅填入本机草稿，未修改光合的商品选择。';
    document.getElementById('shop').focus();
  }

  async function getItems(op) {
    const term = op === 'search' ? query.value.trim() : '';
    if (op === 'search' && !term) {
      note.textContent = '请输入商品关键词或 ID。';
      return;
    }
    resetItems();
    const activeVersion = version;
    const selectedMovie = location.search;
    search.disabled = true;
    read.disabled = true;
    readSelected.disabled = true;
    note.textContent = '正在读取右侧本店商品…';
    try {
      const result = await browserApi.action(op, term);
      if (version !== activeVersion || location.search !== selectedMovie) {
        return;
      }
      if (result.error) {
        note.textContent = result.error;
        return;
      }
      picked = result.picked || [];
      compareSelection();
      if (op === 'selected' && !picked.length) {
        note.textContent = '未读到已选商品。请核对右侧“已选商品”，旧版桌面端需从托盘退出后重开。';
        return;
      }
      const summary = op === 'selected' ? '仅显示本页勾选项，未提交关联或发布。' :
        '候选 ' + result.list.length + ' 件。' + (picked.length ? '已勾选的排在前面。' : '未核实本页勾选项。');
      note.textContent = (result.quota ? '打开前关联栏 ' + result.quota + ' · ' : '') + summary;
      const marked = new Set(picked.map(item => item.id));
      for (const item of [...picked, ...result.list.filter(entry => !marked.has(entry.id))]) {
        const button = document.createElement('button');
        button.textContent = (marked.has(item.id) ? '已选 · ' : '') + item.name + ' · ' + item.id;
        button.title = '填入本机草稿，不修改右侧光合选择';
        button.onclick = () => chooseProduct(item, selectedMovie);
        choices.append(button);
      }
    } catch {
      note.textContent = '本店商品读取失败，请检查右侧登录状态。';
    } finally {
      search.disabled = false;
      read.disabled = false;
      readSelected.disabled = false;
    }
  }

  browserApi.onStatus(message => {
    output.textContent = message;
    resetItems();
  });
  toggle.onclick = () => navigate(panel.hidden ? 'show' : 'hide');
  document.getElementById('loginTaobao').onclick = () => navigate('login');
  document.getElementById('showPublish').onclick = () => navigate('open');
  document.getElementById('refreshBrowser').onclick = () => navigate('refresh');
  document.getElementById('list').addEventListener('click', resetItems);
  query.oninput = resetItems;
  query.onkeydown = event => {
    if (event.key === 'Enter' && !search.disabled) {
      getItems('search');
    }
  };
  search.onclick = () => getItems('search');
  read.onclick = () => getItems('read');
  readSelected.onclick = () => getItems('selected');
  browserApi.action('trial-info').then(plan => {
    if (!plan?.movie) {
      return;
    }
    document.body.classList.add('singleTrial');
    document.querySelector('.lock').textContent = '单条上传联测 · 发布已关闭';
    document.getElementById('trialPanel').hidden = false;
    document.getElementById('trialProduct').textContent = plan.product + ' · ' + plan.itemId;
    document.getElementById('trialTitle').textContent = plan.title;
    document.getElementById('trialDescription').textContent = plan.description;
    const run = document.getElementById('runTrial');
    const status = document.getElementById('trialStatus');
    run.onclick = async () => {
      if (run.disabled || new URLSearchParams(location.search).get('movie') !== plan.movie) {
        return;
      }
      run.disabled = true;
      status.textContent = '正在核对表单和成片，请勿切换页面。';
      try {
        const result = await browserApi.action('trial');
        status.textContent = result.error || result.message;
        if (result.message && !result.error) {
          run.textContent = '已完成联测';
          return;
        }
      } catch {
        status.textContent = '连接中断，请先核对光合页面。';
      }
      run.disabled = false;
      run.textContent = '核对并继续（不重复上传）';
    };
  }).catch(() => {
    output.textContent = '未能读取联测配置。';
  });
  if (!new URLSearchParams(location.search).has('review')) {
    browserApi.onShop?.(navigate);
    const target = new URLSearchParams(location.search).get('shop');
    navigate(['login', 'home'].includes(target) ? target : 'show');
  } else {
    display(false);
    output.textContent = '本机复核 · 可按需登录';
  }
}
