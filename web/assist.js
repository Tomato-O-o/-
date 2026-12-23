'use strict';

function startProductAssist(browserApi, navigate, supportsPicker, generatedFill) {
  const enabled = el('autoUpload');
  const pausePreference = 'jianxu.assistPaused';
  if (sessionStorage.getItem(pausePreference) === '1') {
    enabled.checked = false;
  }
  const list = el('matchList');
  const product = el('matchProduct');
  const initial = el('assistState').textContent;
  const picker = el('pickProduct');
  const submit = el('saveAndFill');
  let resume;
  el('saveDraft').textContent = '仅存草稿';
  el('saveHint').textContent = '“保存并填入淘宝”会上传视频和文案，最后由你发布。';
  el('name').readOnly = true;
  el('reference').readOnly = true;
  document.body.classList.add('productAssist');
  let generation = 0;
  let busy = false;
  let filledItemId = '';
  const show = (message, error = false) => {
    el('assistState').textContent = message;
    el('assistState').classList.toggle('mismatch', error);
  };
  const reset = () => {
    if (busy) {
      return;
    }
    generation += 1;
    filledItemId = '';
    el('uploadNotice').hidden = true;
    el('uploadNotice').textContent = '';
    if (el('filmShelf')) {
      el('filmShelf').href = '/#films';
    }
    el('assistNext').hidden = true;
    document.querySelector('.lock').textContent = enabled.checked ? '自动上传 · 手动发布' : '已暂停自动上传';
    resume = undefined;
    submit.hidden = true;
    picker.hidden = false;
    picker.textContent = '选择商品';
    list.replaceChildren();
    el('cutPanel').hidden = true;
    el('mainOnly').hidden = true;
    el('mainOnly').onclick = null;
    el('chooseSources').hidden = false;
    el('cutPreview').pause();
    el('cutPreview').removeAttribute('src');
    el('cutPreview').hidden = true;
    el('sourceRows').replaceChildren();
    el('sourceTerm').value = '';
    el('sourceHint').textContent = '';
    el('chooseSources').open = false;
    el('matchCount').textContent = '';
    product.hidden = true;
    product.replaceChildren();
    if (dirty || saving) {
      show('请先保存正在修改的草稿，再重新选品。', true);
      return;
    }
    loadId += 1;
    current = '';
    record = null;
    movies = [];
    el('watch').hidden = true;
    el('editor').hidden = true;
    el('video').pause();
    el('video').removeAttribute('src');
    const url = new URL(location.href);
    url.searchParams.delete('movie');
    history.replaceState(null, '', url);
    show(enabled.checked ? initial : '自动上传已暂停。');
  };
  reset();
  picker.onclick = async () => {
    if (!enabled.checked) {
      show('请先开启自动上传并填文案。');
      return;
    }
    if (busy || picker.disabled || saving || dirty) {
      show('请先保存草稿，再换商品。', true);
      return;
    }
    const replace = supportsPicker && (!product.hidden || Boolean(filledItemId));
    if (replace) {
      generation += 1;
    }
    const turn = generation;
    picker.disabled = true;
    enabled.disabled = true;
    show('正在打开本店商品…');
    try {
      const action = replace ? 'replace-product' : supportsPicker ? 'picker' : 'read';
      const result = await browserApi.action(action, '');
      if (turn === generation && !busy) {
        if (result.replaced) {
          sessionStorage.removeItem('assist-active');
          reset();
        }
        show(result.error || '请在右侧选中一件商品，点“确定”。', Boolean(result.error));
      }
    } catch {
      if (turn === generation) {
        show('请在右侧“关联商品”中选择。', true);
      }
    } finally {
      picker.disabled = false;
      enabled.disabled = false;
    }
  };
  el('editor').addEventListener('jianxu-fill-saved', () => {
    if (!resume || !record?.draft || !enabled.checked) {
      show('草稿已保存，请重新选品。', true);
      return;
    }
    if (record.issues.length || !record.draft.description?.trim()) {
      show(record.issues[0] || '请补齐正文。', true);
      return;
    }
    void resume(record.draft);
  });
  enabled.onchange = () => {
    sessionStorage.setItem(pausePreference, enabled.checked ? '0' : '1');
    document.querySelector('.lock').textContent = enabled.checked ? '自动上传 · 手动发布' : '已暂停自动上传';
    reset();
  };
  el('assistNext').onclick = async () => {
    if (filledItemId) {
      await picker.onclick();
    }
  };

  const choose = async (result, row, turn, button, saved) => {
    if (result.localOnly || busy || filledItemId || !enabled.checked || generation !== turn || !button.isConnected ||
        document.hidden || el('shopPanel').hidden || dirty || saving) {
      return;
    }
    busy = true;
    enabled.disabled = true;
    const locked = [list, picker, el('editor'), document.querySelector('header')];
    locked.forEach(node => { node.inert = true; });
    for (const card of list.children) {
      card.setAttribute('aria-pressed', String(card === button));
    }
    show('正在匹配商品和成片…');
    try {
      await openMovie(row.key);
      if (!record || current !== row.key || generation !== turn || dirty || saving ||
          document.hidden || el('shopPanel').hidden) {
        show('成片未能核对，请重新选品。', true);
        return;
      }
      if (row.form?.preview || record.status !== '本机初检通过' || record.blockers?.length !== 0) {
        show('仅供预览，未上传。请先核对同款和画质。', true);
        return;
      }
      if (row.issue && !saved) {
        el('editor').hidden = false;
        submit.hidden = Boolean(row.generated && !generatedFill);
        resume = draft => choose(result, row, turn, button, draft);
        if (record.draft && record.draft.name !== result.name) {
          el('name').value = result.name;
          el('checked').checked = false;
          el('rights').checked = false;
        }
        if (!record.draft && record.groups.length === 1 && (record.groups[0] === result.itemId ||
            record.groups[0].endsWith('-' + result.itemId))) {
          if (row.shop) {
            el('shop').value = row.shop;
          }
          el('channel').value = '逛逛';
          el('reference').value = result.itemId;
          el('name').value = result.name;
          el('parse').click();
        }
        show(submit.hidden ? '已剪好。保存草稿后重新选一次商品即可填入。' :
          '请核对下方同款和发布信息。', true);
        return;
      }
      const offer = row.form;
      if (offer ? (!record.fillOffer || record.fingerprint !== offer.fingerprint ||
          record.fillOffer.itemId !== result.itemId || record.fillOffer.name !== result.name ||
          offer.preview !== record.fillOffer.preview || offer.revision !== record.fillOffer.revision) :
        (record.draft?.itemId !== result.itemId || record.draft?.name !== result.name ||
          record.issues?.length !== 0)) {
        show('成片或商品已变化，请重新核对。', true);
        return;
      }
      show('正在上传并填写标题和正文…');
      const request = { token: result.token, movie: row.key };
      if (offer) {
        request.form = { fingerprint: offer.fingerprint, preview: offer.preview };
      }
      if (row.generated) {
        request.generated = true;
      }
      if (saved) {
        const { shop, revision, fingerprint } = saved;
        request.saved = { shop, revision, fingerprint };
      }
      const reply = await browserApi.action('fill-product', request);
      if (reply.message) {
        filledItemId = result.itemId;
        // A successfully handed-off export is no longer a reusable planning task.
        for (const key of Object.keys(sessionStorage)) {
          if (key.startsWith('assist-job-') && sessionStorage.getItem(key) === row.key) {
            sessionStorage.removeItem(key);
          }
        }
        picker.hidden = false;
        el('editor').hidden = true;
        document.querySelector('.lock').textContent = '已填入 · 等待手动发布';
        el('assistNext').hidden = false;
        list.replaceChildren(button);
        el('matchCount').textContent = '已选 1 条';
        button.querySelector('em').textContent = '已填入';
        show(warning + (reply.message.includes('请手动选一下音乐') ? reply.message : reply.message + ' 请手动选一下音乐。'));
      } else {
        show(reply.error || '状态未确认，请核对光合页面。', true);
      }
    } catch {
      show('连接异常，请核对淘宝页面，未自动重试。', true);
    } finally {
      if (!row.issue || saved) {
        submit.hidden = true;
        resume = undefined;
        generation += 1;
        for (const card of list.children) {
          card.disabled = true;
        }
      }
      locked.forEach(node => { node.inert = false; });
      enabled.disabled = false;
      busy = false;
    }
  };

  const render = async (result, savedTask) => {
    reset();
    if (dirty || saving) {
      return;
    }
    if (result.error) {
      show(result.error, true);
      el('matchCount').textContent = '未匹配';
      return;
    }
    if (!savedTask) {
      sessionStorage.removeItem('assist-active');
    }
    const turn = generation;
    product.hidden = false;
    picker.textContent = '更换商品';
    const id = document.createElement('small');
    id.textContent = '商品 ID ' + result.itemId;
    product.append(result.name, id);
    if (result.localOnly) {
      document.querySelector('.lock').textContent = '仅本机试剪 · 上传已暂停';
      el('uploadNotice').textContent = result.notice;
      el('uploadNotice').hidden = false;
    }
    if (el('filmShelf') && /^[1-9]\d{0,18}$/.test(result.itemId)) {
      el('filmShelf').href = '/#films?item=' + result.itemId;
    }
    // A running desktop from before the multi-selection update returns a single movie.
    const options = result.matches || (result.movie ? [{ key: result.movie, goal: '匹配成片' }] : []);
    const rows = result.localOnly ? [] : [...options].sort((a, b) => Number(Boolean(a.issue)) - Number(Boolean(b.issue)) ||
      (b.score ?? 0) - (a.score ?? 0) || (b.stamp || '').localeCompare(a.stamp || '')).slice(0, 1);
    movies = rows;
    el('matchCount').textContent = rows.length ? rows.length + ' 条' : '查找中…';
    if (!rows.length) {
      const active = () => generation === turn && !filledItemId && enabled.checked && !el('shopPanel').hidden;
      let inventory;
      if (!savedTask && !result.localOnly) {
        try {
          inventory = await assistCut.inventory(result);
        } catch (error) {
          if (active()) {
            show('查找原片失败。' + error.message, true);
          }
          return;
        }
        if (!active()) {
          return;
        }
      }
      if (!savedTask && (!inventory || !assistCut.select(inventory.rows, result).exact) && /^[1-9]\d{7,18}$/.test(result.itemId)) {
        let proof;
        try {
          proof = await assistCut.request('/assist/proof/' + result.itemId);
        } catch (error) {
          if (active()) {
            el('matchCount').textContent = '待核对';
            show('本机试剪核对失败，已停止。' + error.message, true);
          }
          return;
        }
        if (!active()) {
          return;
        }
        if (proof?.previewOnly && proof.name === result.name) {
          el('matchCount').textContent = proof.relatedItem ? '1 条同名商品试片' :
            (proof.supportCount ? '1 条搭配试剪' : '1 条本机试剪');
          el('cutPanel').hidden = false;
          el('chooseSources').hidden = true;
          el('cutPreview').src = '/assist/proof/' + result.itemId + '?version=' + proof.sha;
          el('cutPreview').hidden = false;
          show(proof.note + (result.localOnly ? '' : ' 当前仅有试片，需通过同款核对才能自动填入。'));
          if (proof.relatedItem || result.localOnly) {
            const browse = el('mainOnly');
            browse.hidden = false;
            browse.textContent = proof.sourceCount ? '查看相符原片（' + proof.sourceCount + '）' : '查看相符原片';
            browse.onclick = () => {
              if (active()) {
                browse.hidden = true;
                el('chooseSources').hidden = false;
                void cutForProduct(result, active, show, () => {}, null, true);
              }
            };
          }
          return;
        }
      }
      void cutForProduct(result, active, show, async (movie, shop) => {
        if (active() && !result.localOnly) {
          await render({ ...result, matches: [{ key: movie.key, goal: movie.info.goal, shop, generated: true,
            stamp: movie.file.slice(3, 18), issue: movie.info.fillOffer ? '' : '请核对新成片',
            form: movie.info.fillOffer && { ...movie.info.fillOffer, fingerprint: movie.info.fingerprint } }] });
        }
      }, savedTask, false, inventory);
      return;
    }
    for (const row of rows) {
      const button = document.createElement('button');
      const image = document.createElement('img');
      image.alt = '';
      image.src = '/guanghe/' + row.key + '/cover?position=' + encodeURIComponent(row.cover || '中间');
      const info = document.createElement('span');
      const title = document.createElement('strong');
      title.textContent = row.title || row.goal;
      const stamp = document.createElement('small');
      const time = row.stamp || '';
      const date = time && time.slice(4, 6) + '/' + time.slice(6, 8) + ' ' + time.slice(9, 11) + ':' +
        time.slice(11, 13) + ':' + time.slice(13);
      stamp.textContent = [row.title && row.goal, date].filter(Boolean).join(' · ');
      const action = document.createElement('em');
      action.textContent = row.issue ? '核对草稿' : row.form?.preview ? '仅供预览' : '自动填入';
      info.append(title, stamp, action);
      button.append(image, info);
      button.onclick = () => choose(result, row, turn, button);
      list.append(button);
    }
    if (rows.length === 1 && rows[0].form?.preview) {
      const row = rows[0];
      el('cutPanel').hidden = false;
      el('chooseSources').hidden = true;
      el('cutPreview').src = '/guanghe/' + row.key + '/video';
      el('cutPreview').hidden = false;
      show('仅供本机预览，未上传。');
      return;
    }
    await choose(result, rows[0], turn, list.firstElementChild);
  };
  const poll = async () => {
    const turn = generation;
    let wait = 600;
    try {
      if (!busy && !picker.disabled && enabled.checked && !el('shopPanel').hidden && !document.hidden && !saving) {
        const result = await browserApi.action('watch-product', { filledItemId });
        if (turn !== generation || busy || picker.disabled || !enabled.checked || document.hidden ||
            el('shopPanel').hidden || result.idle || (filledItemId && result.itemId === filledItemId)) {
          return;
        }
        wait = 300;
        if (result.token || result.error) {
          await render(result);
        }
      }
    } catch {
      if (generation === turn && !busy && !filledItemId) {
        reset();
        show('暂时无法读取选品，请重新确认。', true);
      }
      wait = 1500;
    } finally {
      setTimeout(poll, wait);
    }
  };
  const restore = () => {
    if (busy || filledItemId || !enabled.checked || dirty || saving || el('shopPanel').hidden) {
      return;
    }
    try {
      const task = JSON.parse(sessionStorage.getItem('assist-active') || 'null');
      if (task && /^[a-f0-9]{32}$/.test(task.key) && /^\d+$/.test(task.itemId) && Array.isArray(task.ids)) {
        void render({ itemId: task.itemId, name: task.name, localOnly: task.localOnly, notice: task.notice }, task);
      }
    } catch {
      show('未能恢复任务，请核对成片记录。', true);
    }
  };
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      restore();
    }
  });
  restore();
  void poll();
  return () => {
    reset();
    queueMicrotask(restore);
  };
}
