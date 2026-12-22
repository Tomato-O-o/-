'use strict';

// A draft alone is never evidence of publication or approval.
const listingLedger = (() => {
  let rows = [];
  let filter = '全部成片';
  let revision = 0;
  let openRecord;
  let syncStatus = '';
  let checking = false;
  const text = (id, value) => { $(id).textContent = value; };
  const keyOf = movie => movie.file.match(/-([a-f0-9]{32})\.mp4$/)?.[1];
  const audit = movie => movie.platform?.revision === 0 ? '未登记' : movie.platform?.state || '未登记';
  const listing = movie => movie.platform?.listing;
  const published = movie => Boolean(listing(movie)?.videoId) && ['审核中', '通过', '驳回'].includes(audit(movie));
  const title = movie => movie.title || movie.sources?.[0]?.name || movie.file;
  const matches = {
    全部成片: () => true,
    已发布: published,
    已上架: movie => listing(movie)?.status === '已上架',
    审核中: movie => audit(movie) === '审核中',
    通过: movie => audit(movie) === '通过',
    驳回: movie => audit(movie) === '驳回',
    未登记: movie => audit(movie) === '未登记',
    仅有草稿: movie => movie.draft && !listing(movie) && audit(movie) === '未登记',
    已下架: movie => listing(movie)?.status === '已下架',
  };
  function draw() {
    const query = $('ledgerQuery').value.trim().toLowerCase();
    const shop = $('ledgerShop').value;
    const scoped = rows.filter(movie => {
      const product = listing(movie) || movie.draft;
      return (!shop || product?.shop === shop) && [product?.name, product?.shop, product?.itemId,
        product?.videoId, movie.file, title(movie), movie.draft?.title, movie.platform?.reason]
        .some(value => value?.toLowerCase().includes(query));
    });
    const stats = Object.entries(matches).map(([name, test]) => {
      const button = create('button', '', name);
      button.append(create('b', '', String(scoped.filter(test).length)));
      button.setAttribute('aria-pressed', String(filter === name));
      button.onclick = () => {
        filter = name;
        draw();
      };
      return button;
    });
    $('ledgerStats').replaceChildren(...stats);
    const products = new Set(scoped.filter(matches.已上架).map(movie => {
      const product = listing(movie);
      return JSON.stringify([product.shop, product.itemId]);
    }));
    const passed = scoped.filter(matches.通过).length;
    const decided = passed + scoped.filter(matches.驳回).length;
    const rate = decided ? (100 * passed / decided).toFixed(1) + '%（' + passed + '/' + decided + '）' : '暂无结论';
    const submitted = new Set(scoped.filter(published).map(movie => {
      const product = listing(movie);
      return JSON.stringify([product.shop, product.itemId]);
    }));
    text('ledgerCount', '已发布 ' + submitted.size + ' 款商品 · 已上架 ' + products.size + ' 款 · 审核通过率 ' + rate);
    const visible = scoped.filter(matches[filter]);
    const result = visible.map(movie => {
      const row = create('tr');
      const saved = listing(movie);
      const product = saved || movie.draft;
      const name = create('td', '', product?.name || '未关联商品');
      if (product) {
        name.append(create('small', '', [product.shop, product.itemId].join(' · ')));
        if (!saved) {
          name.append(create('small', 'draftLabel', '草稿关联，待核对'));
        }
      }
      const clipTitle = saved && movie.draft?.itemId === saved.itemId ? movie.draft.title : '';
      const clip = create('td', '', clipTitle || title(movie));
      clip.append(create('small', '', movie.file.slice(3, 18) + (saved?.videoId ? ' · ID ' + saved.videoId : '')));
      const online = create('td', matches.已上架(movie) ? 'ledgerGood' : '', published(movie) ? '已发布' : '未确认发布');
      online.append(create('small', '', !saved || saved.status === '待核对' ? '上架待核对' : saved.status));
      const auditCell = create('td', matches.驳回(movie) ? 'ledgerBad' : matches.通过(movie) ? 'ledgerGood' : '', audit(movie));
      if (movie.platform?.reason) {
        auditCell.append(create('small', 'ledgerBad', movie.platform.reason));
      }
      if (movie.platform?.updated) {
        auditCell.append(create('small', '', movie.platform.updated.replace('T', ' ')));
      }
      const actions = create('td');
      const previewButton = create('button', 'text', '看成片');
      previewButton.onclick = () => openRecord(movie.file);
      const edit = create('button', '', '登记结果');
      edit.disabled = movie.platform?.revision < 0 || !stateReady();
      edit.onclick = () => register(movie);
      actions.append(previewButton, edit);
      row.append(name, clip, online, auditCell, actions);
      return row;
    });
    if (!result.length) {
      const row = create('tr');
      const empty = create('td', 'ledgerEmpty', filter === '审核中' && decided
        ? '当前没有待审作品。点“通过”或“驳回”查看已出结果的作品。' : '没有符合条件的本机记录');
      empty.colSpan = 5;
      row.append(empty);
      result.push(row);
    }
    $('ledgerRows').replaceChildren(...result);
    $('ledgerRows').closest('.ledgerTable').scrollTop = 0;
  }
  function stateReady() {
    return state.sample?.listingLedger === true;
  }
  function register(movie) {
    const form = create('form', 'ledgerForm');
    const product = listing(movie) || movie.draft;
    const info = create('p', '', '请按光合实际结果填写。仅保存到本机，不会发视频或提交审核。');
    const input = (label, value, limit, options) => {
      const field = create(options ? 'select' : 'input');
      if (options) {
        options.forEach(option => field.add(new Option(option, option)));
      } else {
        field.maxLength = limit;
      }
      field.value = value || '';
      const line = create('label', '', label);
      line.append(field);
      form.append(line);
      return field;
    };
    const shop = input('店铺', product?.shop, 80);
    const name = input('商品名称', product?.name, 150);
    const id = input('商品 ID', product?.itemId, 19);
    id.pattern = '[1-9][0-9]{0,18}';
    const video = input('光合视频 ID', listing(movie)?.videoId, 100);
    video.pattern = '[A-Za-z0-9_-]+';
    const review = input('淘宝审核', movie.platform.state, 0, ['未送审', '审核中', '通过', '驳回']);
    const status = input('视频上架', listing(movie)?.status || '待核对', 0, ['待核对', '未上架', '已上架', '已下架']);
    const reason = input('驳回原因', movie.platform.reason, 300);
    const update = () => {
      reason.parentElement.hidden = review.value !== '驳回';
      reason.required = !reason.parentElement.hidden;
      video.required = ['已上架', '已下架'].includes(status.value);
    };
    review.onchange = update;
    status.onchange = update;
    update();
    for (const field of [shop, name, id]) {
      field.required = true;
    }
    const confirm = create('input');
    confirm.type = 'checkbox';
    confirm.required = true;
    const check = create('label', 'ledgerCheck');
    check.append(confirm, '已在光合核对店铺、商品和视频结果');
    const save = create('button', 'primary', '保存本机记录');
    form.append(check, info, save);
    form.onsubmit = async event => {
      event.preventDefault();
      if (save.disabled) {
        return;
      }
      save.disabled = true;
      const data = { state: review.value, revision: movie.platform.revision, reason: reason.value,
        listing: { shop: shop.value.trim(), name: name.value.trim(), itemId: id.value.trim(),
          videoId: video.value.trim(), status: status.value } };
      try {
        movie.platform = await request('/history/' + keyOf(movie) + '/review', JSON.stringify(data));
        if (form.isConnected && $('dialog').open) {
          $('dialog').close();
        }
        await load();
      } catch (err) {
        info.textContent = err.status ? err.message : '保存结果未知，请关闭并刷新记录核对。';
        save.disabled = !err.status || err.status === 409 || err.status >= 500;
      }
    };
    dialog('登记结果 · ' + title(movie), form);
  }
  async function load() {
    const turn = ++revision;
    $('ledgerRows').replaceChildren();
    $('ledgerStats').replaceChildren();
    text('ledgerCount', '');
    rows = [];
    text('ledgerSource', '正在核对本机成片与光合草稿…');
    try {
      const [movies, drafts] = await Promise.all([request('/history'), request('/guanghe/list').catch(() => null)]);
      if (turn !== revision) {
        return;
      }
      const byKey = new Map((drafts || []).filter(item => item.draft).map(item => [item.key, item.draft]));
      rows = movies.map(movie => ({ ...movie, draft: byKey.get(keyOf(movie)) }));
      rows.sort((a, b) => Number(Boolean(listing(b))) - Number(Boolean(listing(a))) ||
        Number(Boolean(b.platform?.revision)) - Number(Boolean(a.platform?.revision)) ||
        Number(Boolean(b.draft)) - Number(Boolean(a.draft)));
      const shops = new Set(rows.map(movie => (listing(movie) || movie.draft)?.shop).filter(Boolean));
      const selected = $('ledgerShop').value;
      $('ledgerShop').replaceChildren(new Option('全部店铺', ''), ...[...shops].map(shop => new Option(shop, shop)));
      if (shops.has(selected)) {
        $('ledgerShop').value = selected;
      }
      text('ledgerSource', (stateReady() ? '' : '服务需重启才能登记。') +
        (drafts ? '' : '草稿加载失败。') + (syncStatus || '桌面版可同步光合当前作品页。审核通过和已上架分开统计。'));
      draw();
    } catch {
      if (turn === revision) {
        text('ledgerSource', '成片记录加载失败，请刷新重试。');
      }
    }
  }
  // The editor and the store assistant can be separate processes.
  async function checkLocalUpdates() {
    const inactive = () => document.hidden || $('ledgerPage').hidden || $('dialog').open;
    if (checking || inactive()) {
      return;
    }
    checking = true;
    const turn = revision;
    try {
      const latest = await request('/history');
      if (turn !== revision || inactive()) {
        return;
      }
      const known = new Map(rows.map(row => [row.file, row.platform?.revision]));
      if (latest.length !== rows.length || latest.some(row => !known.has(row.file) ||
          known.get(row.file) !== row.platform?.revision)) {
        syncStatus = '本机审核记录已更新';
        await load();
      }
    } catch {
      if (turn === revision && !inactive()) {
        text('ledgerSource', '本机台账暂时不可用，保留上次结果。');
      }
    } finally {
      checking = false;
    }
  }
  function init(open) {
    setInterval(checkLocalUpdates, 15000);
    openRecord = open;
    $('ledgerQuery').oninput = draw;
    $('ledgerShop').onchange = draw;
    $('ledgerReload').onclick = () => {
      syncStatus = '';
      load();
    };
    $('ledgerSync').onclick = () => {
      syncStatus = '在光合窗口核对当前店铺。搜索或翻页可同步对应作品，返回后自动刷新。';
      text('ledgerSource', syncStatus);
    };
    window.jianxuWorks?.onStatus(message => {
      syncStatus = message;
      if (!$('ledgerPage').hidden) {
        load();
      }
    });
    window.addEventListener('focus', () => {
      if (!$('ledgerPage').hidden && !$('dialog').open) {
        load();
      }
    });
  }
  return { init, load };
})();
