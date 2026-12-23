'use strict';

// Use the same local planning, rendering and inspection endpoints as the editor.
const assistCut = (() => {
  const productType = name => name.match(/山楂(?:球|片|干|卷|条|糕|汁)|牛[轧扎軋]糖|雪花酥|沙琪玛|花生糖|奶糖|坚果酥|芝麻丸|蛋黄酥|辣椒酱|花生酱|果酱|肉脯|调味料|奶粉|肉松|燕麦片|麦片|饼干|蛋糕|面包|酸奶|巧克力/)?.[0];
  const eligible = (row, itemId) => row.video && row.usage && !row.conflict && row.process?.indexState === 'ready' &&
    (!row.selectedMatch || (row.selectedMatch.itemId === itemId &&
      ['高优候选', '自动绑定'].includes(row.selectedMatch.tier))) &&
    (row.state !== '暂缓' || (row.selectedMatch?.tier === '高优候选' && row.last?.actorType === 'AI' &&
      row.last.evidence?.verdict === '待补证')) && !['已解除', '需重审', '原件异常'].includes(row.state) &&
    (!row.bound || row.bound === itemId) && (!row.ids.length || (row.ids.length === 1 && row.ids[0] === itemId));

  const select = (rows, product) => {
    const available = rows.filter(row => eligible(row, product.itemId));
    const verified = available.filter(row => row.deliveryGroup === product.itemId ||
      row.deliveryGroup?.endsWith('-' + product.itemId));
    if (verified.length) {
      const group = verified[0].deliveryGroup;
      return { exact: true, rows: verified.filter(row => row.deliveryGroup === group).slice(0, 6) };
    }
    const exact = available.filter(row => row.bound === product.itemId || (!row.selectedMatch &&
      (row.group === product.itemId || (row.ids.includes(product.itemId) && row.group?.endsWith('-' + product.itemId)))));
    if (exact.length) {
      const group = exact[0].group || product.itemId;
      return { exact: true, rows: exact.filter(row => (row.group || product.itemId) === group).slice(0, 6) };
    }
    if (rows.some(row => row.selectedMatch)) {
      return { exact: false, rows: [] };
    }
    if (available.some(row => Object.hasOwn(row, 'sourceFit'))) {
      const supported = available.filter(row => row.sourceFit?.trial && !row.bound && !row.group && !row.last &&
        row.choices.some(choice => choice.id === product.itemId && !choice.risk));
      supported.sort((a, b) => b.sourceFit.rank - a.sourceFit.rank);
      return { exact: false, rows: supported.slice(0, 6) };
    }
    // Similarity and ingredient words are not evidence of a specific product.
    const composite = productType(product.name);
    const possible = available.filter(row => !row.bound && !row.last && !row.group &&
      (!composite || row.category.includes(composite)) &&
      row.choices.some(choice => choice.id === product.itemId && !choice.risk) &&
      row.labels.includes(row.category) && product.name.includes(row.category));
    const longest = possible.sort((a, b) => b.category.length - a.category.length)[0]?.category;
    return { exact: false, rows: possible.filter(row => row.category === longest).slice(0, 6) };
  };

  function trialSources(rows, itemId) {
    const available = rows.filter(row => eligible(row, itemId) && row.selectedMatch?.strong &&
      row.sourceFit?.trial === true);
    const confirmed = available.filter(row => row.sourceFit.corroborated);
    if (!confirmed.length) {
      return available.slice(0, 1);
    }
    const first = confirmed[0].selectedMatch;
    return confirmed.filter(row => row.selectedMatch.canonical_product === first.canonical_product &&
      row.selectedMatch.product_form === first.product_form).slice(0, 4);
  }

  async function request(path, body, trace) {
    const headers = { 'X-Local-Edit': '1' };
    if (trace) {
      headers['X-Workflow-Id'] = trace;
    }
    const timeout = ['/library/select', '/assist/combinations'].includes(path) ? 300000 : 45000;
    const options = { cache: 'no-store', headers, signal: AbortSignal.timeout(timeout) };
    if (body) {
      options.method = 'POST';
      options.body = body;
      if (!(body instanceof FormData)) {
        headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(body);
      }
    }
    const response = await fetch(path, options);
    const result = await response.json();
    if (!response.ok) {
      const error = new Error(typeof result.detail === 'string' ? result.detail : '本机剪辑请求失败。');
      error.status = response.status;
      throw error;
    }
    return result;
  }

  // Only retry an explicit busy response before the service has accepted a request.
  async function analyze(path, body, trace, current, show) {
    for (let attempt = 0; current(); attempt += 1) {
      try {
        return await request(path, body, trace);
      } catch (error) {
        if (error.status !== 409 || !error.message.startsWith('本机正在分析') || attempt >= 30) {
          throw error;
        }
        if (current()) {
          show('本机正在分析其他素材，等待空闲后自动继续…');
          await new Promise(resolve => setTimeout(resolve, 3000));
        }
      }
    }
  }

  async function inventory(product) {
    const { shops, sourceSearch } = await request('/materials/status');
    if (shops.length !== 1) {
      throw new Error('请先在素材商品复核中确认店铺，避免混用不同店铺的原片。');
    }
    const options = { shop: shops[0], reuse: true };
    if (sourceSearch) {
      options.product = { id: product.itemId, name: product.name };
      if (product.imageUrl) {
        options.product.imageUrl = product.imageUrl;
      }
    }
    const data = await request('/materials/sync', options);
    const saved = data.products[product.itemId];
    if (saved && saved.name !== product.name) {
      throw new Error('店内商品名称有变化，请先更新本店商品。');
    }
    if (sourceSearch) {
      data.rows.forEach(row => {
        row.sourceTerm = row.selectedMatch?.canonical_product || data.sourceTerm;
      });
    }
    return data;
  }

  function subject(rows, product) {
    if (rows[0]?.sourceTerm) {
      return rows[0].sourceTerm;
    }
    const names = rows.flatMap(row => row.labels).filter(label => product.name.includes(label));
    const type = productType(product.name);
    return names.filter(name => !type || name.includes(type)).sort((a, b) => b.length - a.length)[0] || type ||
      product.name.replace(/^(正宗|特产|新款|官方)+/, '').split(/[\d，,、\s]/)[0].slice(0, 16) || '商品';
  }

  async function cut(product, selection, show, current, storage = sessionStorage) {
    if (product.localOnly && selection.exact) {
      selection = { ...selection, exact: false };
    }
    const rows = selection.rows;
    if (!rows.length || !rows.every(row => eligible(row, product.itemId))) {
      throw new Error('原片已变化，请重新选品。');
    }
    const ids = rows.map(row => row.id);
    const cache = 'assist-job-' + (selection.shop || '') + '-' + product.itemId + '-' + Number(selection.exact) + '-' +
      (rows[0].selectedMatch ? [rows[0].sourceTerm, rows[0].selectedMatch.product_form].join('-') + '-' : '') +
      rows.map(row => row.stamp || row.id).join('-');
    if (!current()) {
      return;
    }
    const previous = storage.getItem(cache);
    const key = previous || crypto.randomUUID().replaceAll('-', '');
    const task = { key, cache, ids, exact: selection.exact, itemId: product.itemId, name: product.name,
      localOnly: Boolean(product.localOnly), notice: product.notice,
      shop: selection.shop };
    storage.setItem('assist-active', JSON.stringify(task));
    if (!previous) {
      const form = new FormData();
      const name = subject(rows, product);
      const brief = { prompt: name + '，15秒，3:4', names: rows.map(row => row.name),
        canonical_product: rows[0].selectedMatch?.canonical_product,
        product_form: rows[0].selectedMatch?.product_form,
        seconds: 15, ratio: '3:4', placement: 'feed', fit: 'cover', timing: 'even',
        voice: false, music: true, subtitles: true, strict_sources: true,
        local_cut: true, fill_from_library: false, preview_only: !selection.exact };
      form.append('slots', JSON.stringify(ids));
      form.append('brief', JSON.stringify(brief));
      form.append('itemId', product.itemId);
      storage.setItem(cache, key);
      show('已选 ' + rows.length + ' 条原片，正在分析镜头、编排文案…');
      let receipt;
      try {
        receipt = await analyze('/assist/jobs', form, key, current, show);
      } catch (error) {
        if (error.status === 409 || error.status === 422) {
          forget(task, storage);
          throw error;
        }
        // A disconnected POST may already have started a render. Only read its receipt.
        if (current()) {
          show('正在核对本机是否已接收剪辑任务…');
        }
      }
      if (receipt && receipt.job_id !== key) {
        throw new Error('任务编号不一致，已暂停，请在成片记录核对。');
      }
    }
    return follow(task, show, current, storage);
  }

  function forget(task, storage) {
    if (storage.getItem(task.cache) === task.key) {
      storage.removeItem(task.cache);
    }
    if (JSON.parse(storage.getItem('assist-active') || 'null')?.key === task.key) {
      storage.removeItem('assist-active');
    }
  }

  async function follow(task, show, current, storage = sessionStorage) {
    const { key, itemId, ids, exact } = task;
    for (let count = 0; count < 600 && current(); count += 1) {
      let progress;
      try {
        progress = await request('/jobs/' + key);
      } catch (error) {
        if (error.status !== 404) {
          throw error;
        }
        if (count >= 3) {
          forget(task, storage);
          throw new Error('本机没有此任务记录，请核对成片记录后重新选品。');
        }
        await new Promise(resolve => setTimeout(resolve, 1000));
        continue;
      }
      if (!current()) {
        return;
      }
      if (progress.state === 'failed') {
        forget(task, storage);
        if (/TimeoutExpired|TimeoutError/.test(progress.message)) {
          throw new Error('本机剪辑超时，请先核对成片记录。如未生成，请缩短原片或降低分辨率后重试。');
        }
        throw new Error(progress.message);
      }
      if (progress.state === 'ready') {
        const movie = progress.file.match(/-([a-f0-9]{32})\.mp4$/)?.[1];
        if (movie !== key) {
          throw new Error('成片编号变化，请核对本机记录。');
        }
        let info;
        try {
          info = await request('/guanghe/' + movie);
        } catch (error) {
          throw new Error('已导出「' + progress.file + '」，读取成片记录失败。' + error.message);
        }
        const verified = exact && info.groups.length === 1 &&
          (info.groups[0] === itemId || info.groups[0].endsWith('-' + itemId)) &&
          info.materialIds.length > 0 && info.materialIds.every(id => ids.includes(id));
        return { key: movie, info, verified, file: progress.file };
      }
      show(progress.message + ' · ' + (progress.percent || 0) + '%');
      await new Promise(resolve => setTimeout(resolve, 1200));
    }
    if (current()) {
      throw new Error('仍在等待本机导出，请查看成片记录。');
    }
  }

  return { select, request, inventory, eligible, cut, follow, subject, analyze, trialSources };
})();

if (typeof module !== 'undefined') {
  module.exports = assistCut;
}

// Keep manual source confirmation on the same page. Selections apply to this edit only.
async function cutForProduct(result, current, show, ready, savedTask, browseOnly = false, inventoryData) {
  const panel = el('cutPanel');
  const preview = el('cutPreview');
  const search = el('findSources');
  const browse = el('browseSources');
  const confirm = el('cutSources');
  const term = el('sourceTerm');
  const choices = el('sourceRows');
  const hint = el('sourceHint');
  const selected = new Map();
  let data;
  let cutting = false;
  const report = (message, error) => {
    if (current()) {
      show(message, error);
    }
  };
  const video = url => {
    preview.src = url;
    preview.hidden = false;
  };
  const update = () => {
    browse.disabled = cutting;
    confirm.disabled = cutting || !selected.size;
    const batch = [...selected.values()];
    const formal = !result.localOnly && batch.length && batch[0].deliveryGroup &&
      batch.every(row => row.deliveryGroup === batch[0].deliveryGroup);
    confirm.textContent = formal ? '剪辑并在核对通过后自动填入' : selected.size ? '用所选 ' + selected.size + ' 条原片试剪' : '用所选原片试剪';
  };
  const renderSources = (rows, offset = 0) => {
    choices.replaceChildren();
    choices.scrollTop = 0;
    const page = rows.slice(offset, offset + 24);
    if ((data.reusable || data.batchBinding) && page.length > 1 && page.every(row => row.selectedMatch?.strong)) {
      const pick = document.createElement('button');
      pick.type = 'button';
      const group = page.slice(0, 6);
      pick.textContent = (page.length > 6 ? '勾选前 6 条' : '勾选本页 ' + group.length + ' 条') + '高优候选';
      pick.onclick = () => {
        if (cutting || !current()) {
          return;
        }
        selected.clear();
        group.forEach(row => selected.set(row.id, row));
        renderSources(rows, offset);
      };
      choices.append(pick);
    }
    for (const row of page) {
      const label = document.createElement('label');
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = selected.has(row.id);
      input.onchange = () => {
        if (input.checked && selected.size >= 6) {
          input.checked = false;
          hint.textContent = '一次最多选择 6 条。';
        } else if (input.checked) {
          selected.set(row.id, row);
        } else {
          selected.delete(row.id);
        }
        update();
      };
      const image = document.createElement('img');
      image.alt = '';
      image.src = '/library/' + row.id + '/thumb';
      const title = document.createElement('span');
      title.textContent = row.name;
      const detail = document.createElement('small');
      const score = row.selectedMatch?.visualScore;
      const second = row.selectedMatch?.secondFrame;
      const photo = Number.isFinite(score) && Number.isFinite(second) ?
        ' · 主图对照两帧 ' + score.toFixed(2) + ' / ' + second.toFixed(2) : '';
      detail.textContent = (row.sourceFit?.reason || row.category) + photo + ' · ' + row.id.slice(0, 8);
      title.append(detail);
      const play = document.createElement('button');
      play.type = 'button';
      play.textContent = '预览';
      play.onclick = event => {
        event.preventDefault();
        video('/library/' + row.id + '/media');
      };
      label.append(input, image, title, play);
      choices.append(label);
    }
    if (rows.length > 24) {
      const pages = document.createElement('div');
      pages.className = 'row';
      for (const step of [-24, 24]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = step < 0 ? '上一页' : '下一页';
        button.disabled = offset + step < 0 || offset + step >= rows.length;
        button.onclick = () => renderSources(rows, offset + step);
        pages.append(button);
      }
      choices.append(pages);
    }
    hint.textContent = rows.length ? (offset + 1) + '–' + Math.min(offset + 24, rows.length) + ' / ' + rows.length +
      ' 条原片，核对包装、品名和规格后勾选。' : '无可用候选，可输入文件名查找原片。';
    update();
  };
  const candidates = () => data.rows.filter(row => assistCut.eligible(row, result.itemId) &&
    (data.batchBinding ? row.selectedMatch?.tier === '高优候选' : !row.last) && !row.bound && !row.group);
  const find = () => {
    if (!current() || cutting || !term.value.trim()) {
      return;
    }
    selected.clear();
    const query = term.value.trim();
    choices.replaceChildren();
    const available = candidates();
    const suggested = query === data.sourceTerm;
    const found = suggested ? available.filter(row => row.sourceFit).sort((a, b) => b.sourceFit.rank - a.sourceFit.rank) :
      available.filter(row => row.name.toLowerCase().includes(query.toLowerCase()) ||
        row.id.startsWith(query) || row.labels.some(word => word === query));
    renderSources(found);
    if (!found.length) {
      const conflict = data.rows.find(row => row.selectedMatch?.tier === '冲突排除' &&
        (row.bound === result.itemId || row.ids?.includes(result.itemId) || row.group === result.itemId));
      report(conflict ? '同款素材冲突，已停止。' + conflict.selectedMatch.reason :
        '没有可核实的「' + query + '」原片，已停止剪辑。' +
        (suggested && data.sourceGap ? (data.reusable ? '' : '请补充') + data.sourceGap + '。' : ''), true);
      hint.textContent = data.batchBinding ? '可在素材库核对主商品与形态。' : '可以输入原片文件名或编号，也可以浏览原片。';
    } else {
      report(suggested ? (data.reusable || data.batchBinding ? found.length + ' 条待核对原片 · ' + data.sourceSummary :
        '找到 ' + found.length + ' 条候选原片，请核对商品和规格。') :
        '已按关键词查找，请核对商品与规格。');
    }
  };
  const run = async selection => {
    if (result.localOnly) {
      selection = { ...selection, exact: false };
    }
    cutting = true;
    el('mainOnly').hidden = true;
    search.disabled = true;
    choices.inert = true;
    update();
    try {
      if (!selection.restoring && !selection.exact) {
        if (!selection.specified && data.products[result.itemId]) {
          report('正在核对预生产库存…');
          const path = '/assist/stock/' + result.itemId + '?' + new URLSearchParams({ shop: data.shop });
          const offer = await assistCut.request(path);
          if (!current()) {
            return;
          }
          if (!offer.previewOnly || offer.name !== result.name) {
            throw new Error('库存与商品信息不符，请重新核对。');
          }
          if (offer.rows.length) {
            const row = offer.rows[0];
            el('matchCount').textContent = '1 条库存试片';
            video(path + '&version=' + row.id);
            report(row.term + ' · ' + row.seconds + ' 秒，直接播放已有试片。同款未确认，未上传。');
            return;
          }
        }
        report('正在核对商品主体、镜头动作和搭配场景…');
        const proof = await assistCut.request('/assist/combinations', {
          item: result.itemId, sources: selection.specified ? selection.rows.map(row => row.id) : [],
        });
        if (!current()) {
          return;
        }
        if (proof?.available) {
          if (!proof.previewOnly || proof.name !== result.name) {
            throw new Error('商品信息已变化，请重新核对。');
          }
          el('matchCount').textContent = proof.supportCount ? '1 条搭配试剪' : '1 条原片试剪';
          video('/assist/combinations/' + result.itemId + '?version=' + proof.sha);
          report(proof.note + (result.localOnly ? '' : ' 本次没有通过同款核对的正式剪辑来源，试片不会自动填入。'));
          return;
        }
        if (!selection.rows.length && data.reusable) {
          selection = { ...selection, rows: assistCut.trialSources(data.rows, result.itemId) };
        }
        if (!selection.rows.length) {
          const reason = data.reusable && data.sourceGapCode ? data.sourceGap + '。' : proof.reason;
          report(reason + (!data.reusable && data.sourceGap ? '请补充' + data.sourceGap + '。' : '') +
            (choices.childElementCount ? '可核对下方候选原片。' : ''), true);
          return;
        }
      }
      if (selection.exact && !selection.restoring) {
        report('已核对同款，正在剪辑，初检通过后自动填入。');
      }
      const movie = savedTask && selection.restoring ?
        await assistCut.follow(savedTask, report, current) :
        await assistCut.cut(result, { ...selection, shop: data.shop }, report, current);
      if (!current() || !movie) {
        return;
      }
      if (!result.localOnly && !selection.restoring && movie.verified && movie.info.status === '本机初检通过' &&
          movie.info.blockers?.length === 0 && (movie.info.fillOffer?.preview === false || !movie.info.draft)) {
        panel.hidden = true;
        await ready(movie, data.shop);
        return;
      }
      el('matchCount').textContent = movie.verified ? '1 条预览' : '1 条试剪';
      video('/guanghe/' + movie.key + '/video');
      if (movie.verified) {
        report('仅供本机预览，未上传。' + (movie.info.blockers[0] || '请核对成片。'), Boolean(movie.info.blockers.length));
      } else {
        const quality = movie.info.blockers.find(reason => !/同款|授权|登记|本机初检通过记录/.test(reason));
        report('试剪已保存，同款未核实，不会上传。' + (quality || '请核对下方原片。'), Boolean(quality));
        const all = candidates().filter(row => row.sourceFit || selection.rows.some(item => item.id === row.id));
        renderSources(all);
        el('chooseSources').open = true;
      }
    } catch (error) {
      if (current()) {
        el('chooseSources').open = true;
        renderSources(candidates().filter(row => row.sourceFit));
        report(error.message.startsWith('已导出') ? error.message : '自动剪辑未完成。' + error.message, true);
      }
    } finally {
      if (current()) {
        cutting = false;
        search.disabled = false;
        choices.inert = false;
        update();
      }
    }
  };
  report('正在从素材库查找同款原片…');
  try {
    data = inventoryData || await assistCut.inventory(result);
    if (!current()) {
      return;
    }
    const selection = assistCut.select(data.rows, result);
    el('matchCount').textContent = data.rows.length + ' 条候选原片';
    panel.hidden = false;
    choices.inert = false;
    choices.replaceChildren();
    search.disabled = false;
    browse.textContent = data.batchBinding ? '全部候选' : '浏览原片';
    search.onclick = find;
    browse.onclick = () => {
      if (!current() || cutting) {
        return;
      }
      term.value = '';
      renderSources(candidates());
      report(data.batchBinding ? '仅显示待核对原片，核对同款后勾选。' : '正在浏览可用原片。勾选同款后即可开剪。');
    };
    term.onkeydown = event => {
      if (event.key === 'Enter') {
        event.preventDefault();
        void find();
      }
    };
    term.value = data.sourceTerm || assistCut.subject(selection.rows, result);
    el('chooseSources').open = false;
    hint.textContent = '';
    update();
    confirm.onclick = async () => {
      if (!current() || cutting || !selected.size) {
        return;
      }
      const batch = [...selected.values()];
      el('chooseSources').open = false;
      const checked = assistCut.select(batch, result);
      await run({ rows: batch, exact: checked.exact && checked.rows.length === batch.length, specified: true });
    };
    if (browseOnly) {
      el('chooseSources').open = true;
      find();
      return;
    }
    if (!savedTask && data.reusable && data.sourceGapCode && !data.rows.length) {
      el('matchCount').textContent = '0 条候选原片';
      el('chooseSources').open = true;
      hint.textContent = '已核对当前素材库，未找到可直接使用的原片。';
      report(data.sourceGap + '。', true);
      return;
    }
    if (savedTask) {
      const rows = data.rows.filter(row => savedTask.ids.includes(row.id) && assistCut.eligible(row, result.itemId));
      if (data.shop !== savedTask.shop || rows.length !== savedTask.ids.length) {
        throw new Error('店铺或原片已变化，请重新选品。');
      }
      report('正在恢复上次剪辑进度…');
      await run({ rows, exact: savedTask.exact, restoring: true });
    } else if (selection.rows.length) {
      await run(selection);
    } else {
      el('chooseSources').open = true;
      find();
      if (data.products[result.itemId] && !data.rows.some(row =>
        row.selectedMatch?.tier === '冲突排除' && (row.bound === result.itemId || row.ids?.includes(result.itemId)))) {
        await run(selection);
      }
    }
  } catch (error) {
    if (current()) {
      el('matchCount').textContent = '待核对';
      report('查找原片失败。' + error.message, true);
    }
  }
}
