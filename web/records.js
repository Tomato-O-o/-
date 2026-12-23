'use strict';

const recordPage = (() => {
  const pageKey = 'jianxu.records.view';
  const visible = () => !$('recordsPage').hidden;
  const stamp = file => file.replace(/^成片-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2}).*$/, '$1-$2-$3 $4:$5:$6');
  const title = item => item.title?.trim() || item.sources?.[0]?.name || '成片 ' + stamp(item.file).slice(-8);
  const size = item => item.size ? (item.size / 1048576).toFixed(1) + ' MB' : '';
  const status = item => item.quality?.status || '待复核';
  const media = file => '/output/' + encodeURIComponent(file);
  const tabs = ['all', 'examples', 'issues', 'passed'];
  const duration = n => {
    if (!Number.isFinite(n) || n < 0) {
      return '';
    }
    const value = Math.round(n);
    return Math.floor(value / 60) + ':' + String(value % 60).padStart(2, '0');
  };
  function filtered(entries, query, source, oldest) {
    const term = query.trim().toLowerCase();
    const matches = entries.filter(({ item, sample }) => {
      const list = item?.sources || [];
      if (source && !list.some(s => s.from === source)) {
        return false;
      }
      return !term || [item && title(item), item?.file, item && stamp(item.file), sample?.goal,
        ...(item?.originals || []).map(row => row.name),
        ...list.flatMap(s => [s.name, s.identity, s.commonAction])].some(value => value?.toLowerCase().includes(term));
    });
    matches.sort((a, b) => (oldest ? 1 : -1) * (a.item?.file || '').localeCompare(b.item?.file || ''));
    return matches;
  }
  let handlers;
  let mode = 'all';
  let oldest = false;
  let groups = {};
  let observer;
  let chosen;
  let position = 0;
  let detailOpen = false;
  let selected = '';
  let videoTime = 0;
  let lastShot = -1;
  let waiting = false;
  let sourceError = false;

  function remember() {
    if (visible() && !waiting) {
      const rows = $('recordsRows');
      if (rows.clientHeight) {
        position = rows.scrollTop;
      }
      const player = $('recordsPlayer');
      if (chosen?.item && player.readyState && player.currentSrc === player.src) {
        videoTime = player.currentTime;
      }
    }
    sessionStorage.setItem(pageKey, JSON.stringify({
      mode, oldest, position, selected, videoTime, detailOpen,
      query: $('recordsQuery').value, source: $('recordsSource').value,
    }));
  }
  function restoreView() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(pageKey) || '{}');
      mode = tabs.includes(saved.mode) ? saved.mode : 'all';
      oldest = saved.oldest === true;
      detailOpen = saved.detailOpen === true;
      position = Number(saved.position) || 0;
      videoTime = Number(saved.videoTime) || 0;
      selected = saved.selected || '';
      $('recordsQuery').value = saved.query || '';
      $('recordsSource').value = saved.source || '';
    } catch {
      sessionStorage.removeItem(pageKey);
    }
  }
  function clearFilters() {
    $('recordsQuery').value = '';
    $('recordsSource').value = '';
    position = 0;
  }
  function focusRecord() {
    mode = 'all';
    oldest = false;
    detailOpen = true;
    clearFilters();
  }
  function show(tab) {
    $('player').pause();
    if (tab) {
      mode = tab;
      detailOpen = false;
      clearFilters();
    }
    document.body.classList.add('inRecords');
    $('recordsPage').hidden = false;
    $('desk').removeAttribute('aria-current');
    $('history').setAttribute('aria-current', 'page');
    document.title = '成片记录 · 剪序';
    $('recordsBody').classList.remove('detailOpen');
  }
  function unload(video) {
    video.pause();
    video.removeAttribute('src');
    video.load();
  }
  function hide() {
    if (visible()) {
      recordProcess.clear();
      remember();
      $('recordsPlayer').pause();
      observer.disconnect();
      $('recordsRows').replaceChildren();
      $('recordsPage').hidden = true;
      $('history').removeAttribute('aria-current');
      document.body.classList.remove('inRecords');
    }
    document.title = '剪序 · 光合短视频';
  }
  function loading() {
    recordProcess.clear();
    $('reviewStats').disabled = true;
    if (!waiting && $('recordsRows').children.length) {
      remember();
    }
    waiting = true;
    $('recordsRefresh').disabled = true;
    $('recordsBody').inert = true;
    $('recordsTotal').textContent = '正在读取成片…';
    $('recordsPlayer').pause();
  }
  function ready() {
    waiting = false;
    $('recordsBody').inert = false;
    $('recordsRefresh').disabled = false;
  }
  function error() {
    ready();
    $('recordsTotal').textContent = '读取失败，请刷新重试';
    const retry = create('button', '', '重新读取');
    retry.onclick = handlers.reload;
    $('recordsRows').replaceChildren(retry);
    sourceError = true;
    clearDetail('读取失败，请检查本机剪辑服务。');
  }
  function render(items, samples) {
    ready();
    $('reviewStats').disabled = false;
    sourceError = false;
    const all = items.map(item => ({ item }));
    groups = {
      all,
      issues: all.filter(({ item }) => item.quality?.blockers?.length || item.platform?.state === '驳回'),
      passed: all.filter(({ item }) => item.quality?.inspection && !item.quality.blockers.length &&
        item.platform?.state !== '驳回'),
      examples: samples.map(sample => ({
        sample,
        item: items.find(item => item.title === sample.goal && item.sources?.length &&
          item.sources.every(s => s.assetId === sample.item.id)),
      })),
    };
    draw(true);
  }
  function makeRow(entry) {
    const { item, sample } = entry;
    const list = item?.sources || [];
    const row = create('button', 'recordRow');
    const cover = create('span', 'recordCover');
    cover.append(icon('movie'));
    if (item) {
      const video = create('video');
      video.muted = true;
      video.playsInline = true;
      video.preload = 'none';
      video.tabIndex = -1;
      video.setAttribute('aria-hidden', 'true');
      video.dataset.url = media(item.file) + '#t=0.25';
      const badge = create('small', '', duration(list.at(-1)?.end));
      video.onloadedmetadata = () => { badge.textContent = duration(video.duration); };
      video.onloadeddata = () => video.classList.add('ready');
      cover.append(video, badge);
      observer.observe(video);
    }
    const copy = create('span', 'recordDescription');
    const variant = item?.quality?.inspection?.variant;
    const label = variant ? variant + ' · ' + item.title.split(' · ')[0] : item ? title(item) : sample.goal;
    const name = create('b', '', label);
    name.title = name.textContent;
    const meta = item ? [stamp(item.file), list.length ? list.length + ' 镜' : '', size(item)] : ['人工标注 · 本机剪辑'];
    const line = create('span', 'recordTags');
    const tag = create('span', 'statusBadge', item ? status(item) : '待生成');
    tag.classList.toggle('cleared', status(item || {}) === '本机初检通过' && item?.platform?.state !== '驳回');
    if (item?.quality?.blockers?.length || item?.platform?.state === '驳回') {
      tag.classList.add('blocked');
    }
    line.append(tag);
    if (item?.platform?.state && item.platform.state !== '未送审') {
      line.append(create('small', 'auditState', '淘宝' + item.platform.state));
    }
    const sources = sourceCompare.groups(list);
    if (sources.length) {
      const names = sources.map(s => s.name).join('、');
      const summary = create('small', '', '素材库 · ' + names);
      summary.title = names;
      line.append(summary);
    } else if (list.length) {
      line.append(create('small', '', [...new Set(list.map(s => s.from))].join(' / ')));
    }
    copy.append(name, create('small', '', meta.filter(Boolean).join('  ·  ')), line);
    row.append(cover, copy);
    row.onclick = () => {
      choose(entry, row);
      detailOpen = true;
      $('recordsBody').classList.add('detailOpen');
      remember();
    };
    return row;
  }
  function clearDetail(message) {
    recordProcess.clear();
    const player = $('recordsPlayer');
    player.onloadedmetadata = null;
    player.onerror = null;
    if (player.hasAttribute('src')) {
      unload(player);
    }
    for (const id of ['recordsPlayer', 'recordsSave', 'recordsFlow', 'recordsStatus', 'recordsWarning', 'recordsRun']) {
      $(id).hidden = true;
    }
    $('recordsName').textContent = '成片预览';
    $('recordsName').removeAttribute('title');
    $('recordsFormat').textContent = '';
    $('recordsCount').textContent = '';
    $('mixVersions').hidden = true;
    $('recordsShots').replaceChildren();
    $('inspectionSummary').hidden = true;
    $('recordsMessage').hidden = false;
    $('recordsMessage').textContent = message;
    sourceCompare.summary($('recordsUsage'), null, player);
    chosen = null;
  }
  function draw(restore = false) {
    if (!visible() || waiting || sourceError || !groups[mode]) {
      return;
    }
    const entries = filtered(groups[mode], $('recordsQuery').value, $('recordsSource').value, oldest);
    for (const button of $('recordsTabs').children) {
      button.setAttribute('aria-pressed', String(button.dataset.category === mode));
      button.querySelector('span').textContent = groups[button.dataset.category].length;
    }
    $('recordsReference').hidden = mode !== 'examples';
    $('recordsTotal').textContent = '共 ' + entries.length + ' 条';
    $('recordsSort').replaceChildren(oldest ? '最早优先' : '最新优先', icon(oldest ? 'arrow-up' : 'arrow-down'));
    const rows = $('recordsRows');
    observer.disconnect();
    rows.replaceChildren(...entries.map(makeRow));
    $('recordsBody').classList.remove('detailOpen');
    detailOpen = restore && detailOpen && entries.length > 0;
    if (!entries.length) {
      const narrowed = $('recordsQuery').value || $('recordsSource').value;
      const msg = narrowed ? '没有匹配的成片' : mode === 'issues' ? '暂无未通过检查的成片' :
        mode === 'examples' ? '暂无可用的实拍示范' : mode === 'passed' ? '暂无本机初检通过的成片' : '暂无成片';
      const empty = create('div', 'recordsEmpty');
      empty.append(create('p', '', msg));
      if (narrowed) {
        const reset = create('button', '', '清空筛选');
        reset.onclick = () => {
          clearFilters();
          draw();
        };
        empty.append(reset);
      }
      rows.append(empty);
      clearDetail(msg);
      remember();
      return;
    }
    const preferred = handlers.current() || selected;
    const idx = Math.max(0, entries.findIndex(e => e.item?.file === preferred));
    rows.scrollTop = restore ? position : 0;
    const active = rows.children[idx];
    if ((!restore || selected !== preferred) &&
        (active.offsetTop < rows.scrollTop || active.offsetTop + active.offsetHeight > rows.scrollTop + rows.clientHeight)) {
      rows.scrollTop = Math.max(0, active.offsetTop - 10);
    }
    choose(entries[idx], active);
    $('recordsBody').classList.toggle('detailOpen', detailOpen);
  }
  function followShot() {
    const player = $('recordsPlayer');
    const list = chosen?.item?.sources || [];
    const i = sourceCompare.indexAt(list, player.currentTime);
    if (i === lastShot || i < 0) {
      return;
    }
    lastShot = i;
    recordProcess.follow(i);
    const rail = $('recordsShots');
    const row = rail.children[i];
    rail.querySelector('[aria-current]')?.removeAttribute('aria-current');
    row.setAttribute('aria-current', 'true');
    if (row.offsetTop < rail.scrollTop || row.offsetTop + row.offsetHeight > rail.scrollTop + rail.clientHeight) {
      rail.scrollTop = Math.max(0, row.offsetTop - 8);
    }
  }
  function showVersions(item) {
    const rail = $('mixVersions');
    const audit = item.quality?.inspection;
    rail.hidden = !audit?.batch?.mixed;
    rail.replaceChildren();
    if (rail.hidden) {
      return;
    }
    const options = create('div');
    for (const file of audit.batch.files) {
      const next = groups.all.find(entry => entry.item.file === file)?.item;
      if (!next?.quality?.inspection?.variant) {
        continue;
      }
      const info = next.quality.inspection;
      const button = create('button', '', info.index + ' ' + info.variant);
      button.setAttribute('aria-pressed', String(file === item.file));
      button.onclick = () => {
        if (file !== selected) {
          mode = 'all';
          clearFilters();
          handlers.select(next);
          draw();
          $('recordsBody').classList.add('detailOpen');
          detailOpen = true;
          remember();
        }
      };
      options.append(button);
    }
    const common = item.sources.find(s => s.commonAction);
    const caption = (common ? '通用 · ' + common.commonAction + ' · ' + common.name + '　' : '') +
      (options.childElementCount > 1 ? '同批最高重叠 ' + audit.peerOverlap + '%' : '仅保留一版');
    rail.append(create('b', '', '同批混剪'), options, create('small', '', caption));
  }
  function choose(entry, button) {
    const { item, sample } = entry;
    const player = $('recordsPlayer');
    $('recordsRows').querySelector('[aria-current]')?.removeAttribute('aria-current');
    button.setAttribute('aria-current', 'true');
    if (!item) {
      clearDetail('此实拍示范还未生成，可使用本机原片生成。');
    }
    chosen = entry;
    $('recordsName').textContent = item ? title(item) : sample.goal;
    $('recordsName').title = $('recordsName').textContent;
    $('recordsRun').hidden = !sample;
    if (sample) {
      $('recordsRun').textContent = item ? '重新生成' : '生成示范';
      $('recordsRun').onclick = () => handlers.sample(sample);
    }
    if (!item) {
      return;
    }
    if (selected === item.file && player.readyState && player.getAttribute('src') === media(item.file)) {
      videoTime = player.currentTime;
    } else if (selected !== item.file) {
      videoTime = 0;
    }
    selected = item.file;
    if (handlers.current() !== item.file) {
      handlers.select(item);
    }
    const list = item.sources || [];
    const tag = $('recordsStatus');
    tag.hidden = false;
    tag.textContent = status(item);
    const problem = item.platform?.state === '驳回' ? '淘宝驳回 · ' + item.platform.reason : item.quality?.blockers?.[0];
    showVersions(item);
    showInspection(item);
    tag.classList.toggle('blocked', Boolean(problem));
    tag.classList.toggle('cleared', status(item) === '本机初检通过' && !problem);
    const warning = $('recordsWarning');
    warning.hidden = !problem;
    warning.textContent = problem || '';
    warning.title = warning.textContent;
    $('recordsMessage').hidden = true;
    $('recordsSave').hidden = false;
    $('recordsSave').href = media(item.file);
    $('recordsSave').download = status(item) + '-' + item.file;
    $('recordsFlow').hidden = false;
    $('recordsFlow').onclick = () => handlers.flow(item);
    $('recordsCount').textContent = list.length ? list.length + ' 镜' : '';
    sourceCompare.summary($('recordsUsage'), item, player);
    lastShot = -1;
    const seek = index => {
      player.currentTime = list[index].start + .02;
      player.play().catch(() => notify('请在播放器中继续播放。'));
    };
    const shotRows = list.map((shot, i) => {
      const row = create('button', 'recordShot');
      const text = create('span');
      text.append(create('b', '', shot.name), create('small', '',
        [shot.from + shot.type, shot.identity, sourceCompare.range(shot),
          shot.picture ? shot.picture.width + '×' + shot.picture.height + ' · ' + shot.picture.fps + ' 帧/秒' +
            (shot.picture.fit === 'cover' ? ' · 全屏铺满 ' + shot.picture.zoom + '×' :
              (shot.picture.protected ? ' · 已减少放大' : '')) : '', shot.licensed ? '授权已登记' : ''].filter(Boolean).join(' · ')));
      row.append(create('span', 'shotOrder', String(i + 1).padStart(2, '0')), text,
        create('small', 'shotTime', shot.start + '–' + shot.end + 's'));
      row.onclick = () => seek(i);
      return row;
    });
    $('recordsShots').replaceChildren(...shotRows);
    recordProcess.show(item, seek);
    if (!list.length) {
      $('recordsShots').append(create('small', '', '这条旧片没有逐镜记录。'));
    }
    $('recordsShots').scrollTop = 0;
    player.hidden = false;
    const describe = () => {
      $('recordsFormat').textContent = [player.videoWidth + ' × ' + player.videoHeight,
        duration(player.duration), size(item)].filter(Boolean).join(' · ');
      if (videoTime > 0 && videoTime < player.duration && player.paused) {
        player.currentTime = videoTime;
      }
      followShot();
    };
    player.onloadedmetadata = describe;
    player.onerror = () => {
      $('recordsMessage').textContent = '无法读取成片，请检查文件或刷新记录。';
      $('recordsMessage').hidden = false;
      player.hidden = true;
    };
    if (player.getAttribute('src') !== media(item.file) || player.error) {
      player.pause();
      $('recordsFormat').textContent = size(item);
      player.src = media(item.file);
    } else if (player.readyState) {
      describe();
    }
    followShot();
    remember();
  }
  function approvalRate(all, field) {
    const count = state => all.filter(result => result?.[field] === state).length;
    const passed = count('通过');
    const rejected = count('驳回');
    const reviewed = passed + rejected;
    if (!reviewed) {
      return { passed, rejected, reviewed, rate: null, above: null, needed: null };
    }
    const above = passed * 100 > reviewed * 95;
    // With no further rejections, the denominator must exceed 20 times the rejection count.
    const needed = Math.max(0, 20 * rejected + 1 - reviewed);
    const rate = (passed * 100 / reviewed).toFixed(2);
    return { passed, rejected, reviewed, rate, above, needed };
  }
  function openStats() {
    const all = (groups.all || []).map(entry => entry.item.platform);
    const count = state => all.filter(result => result?.state === state).length;
    const invalid = count('记录异常');
    const unknown = all.filter(result => result?.firstDecision === '未知').length;
    const box = create('div', 'inspectionPanel');
    box.append(create('b', '', '目标为严格超过 95%，恰好 95% 不达标'));
    function metric(label, field, missing) {
      const stats = approvalRate(all, field);
      if (!stats.reviewed) {
        box.append(create('p', '', `${label} · 暂无已登记的审核结论`));
        return;
      }
      const status = missing ? '记录不全，待核对' : (stats.above ? '当前样本达标' : '当前样本未达标');
      const display = stats.rate === '95.00' && stats.passed * 100 !== 95 * stats.reviewed
        ? (stats.above ? '>95%' : '<95%') : `${stats.rate}%`;
      box.append(create('h2', '', `${label} ${display}`),
        create('p', '', `${status} · 通过 ${stats.passed} 条 · 驳回 ${stats.rejected} 条 · 共 ${stats.reviewed} 条`));
      if (!missing && stats.needed) {
        box.append(create('p', '', `若不再新增驳回，至少还需 ${stats.needed} 条新成片连续通过。`));
      }
    }
    metric('最新审核通过率', 'state', invalid);
    metric('首次审核通过率', 'firstDecision', invalid + unknown);
    box.append(create('p', '', `审核中 ${count('审核中')} 条 · 未送审 ${count('未送审')} 条 · 异常 ${invalid} 条 · 首审未知 ${unknown} 条`),
      create('p', '', '统计当前目录同步或登记的光合结果，每个成片文件计一次。通过率 = 通过数 ÷（通过数 + 驳回数）。首审保留第一次结论。未出结果和本机质检不计入。'));
    const counts = new Map();
    all.filter(r => r?.state === '驳回').forEach(r => counts.set(r.reason, 1 + (counts.get(r.reason) || 0)));
    if (counts.size) {
      box.append(create('b', '', '驳回原因'));
      [...counts].sort((a, b) => b[1] - a[1]).forEach(([label, n]) => box.append(create('p', '', n + ' 条 · ' + label)));
    }
    dialog('淘宝光合审核统计', box);
  }
  function showInspection(item) {
    const summary = $('inspectionSummary');
    const audit = item.quality?.inspection;
    const result = item.platform || { state: '未送审', revision: 0 };
    summary.hidden = false;
    const open = create('button', 'text', '质检详情');
    const register = create('button', 'text', '淘宝 · ' + result.state);
    const caption = audit ? '原片最高占比 ' + (audit.share ?? 0) +
      (audit.variant ? '% · 历史最高重叠 ' : '% · 历史及同批最高重叠 ') + audit.overlap + '%' : '未执行新版自动质检';
    const head = create('div');
    head.append(open, register);
    const movieKey = item.file?.match(/-([0-9a-f]{32})\.mp4$/)?.[1];
    if (movieKey && state.sample?.guangheStage) {
      const stage = create('a', 'text', '关联商品');
      stage.href = '/guanghe?movie=' + movieKey;
      head.append(stage);
    }
    summary.replaceChildren(head, create('small', '', caption));
    open.onclick = () => {
      const box = create('div', 'inspectionPanel');
      box.append(create('h2', '', status(item)));
      if (audit) {
        if (audit.variant) {
          box.append(create('p', '', audit.variant + ' · 本批已保存 ' + audit.batch.files.length +
            ' 版 · 最高取材重叠 ' + audit.peerOverlap + '%'));
        }
        box.append(create('p', '', '目标 ' + audit.batch.requested + ' 条 · 本机初检通过 ' +
          audit.batch.accepted + ' 条 · 已渲染 ' + audit.batch.rendered + ' 条候选'),
        create('p', '', (audit.lead || '没有实拍视频') + ' · ' + caption),
        create('p', '', audit.fps + ' 帧/秒 · ' +
          (!Number.isInteger(audit.fullFrame) ? audit.protected + ' 镜减少放大' : audit.fullFrame + ' 镜全屏铺满') +
          ' · 片内复用 ' + audit.internal + '%'),
        create('p', '', '对比 ' + audit.history + ' 条有效记录，长文案最高相似度 ' + audit.copy + '%。'));
        if (audit.editorial?.length) {
          box.append(create('b', '', '逐镜复检 · ' + audit.evidenceSources + ' 份来源有主体线索'));
          audit.editorial.forEach(row => {
            const voice = row.voiceMatch === undefined ? '' : ' · 口播转写相似度 ' + row.voiceMatch + '%';
            const overlay = row.extraText === undefined ? '文字未复核' : '其他文字 ' + row.extraText + ' 处';
            box.append(create('p', '', '第 ' + row.shot + ' 镜 ' + row.start.toFixed(1) + ' 秒 · ' +
              (row.topic || '实拍') + ' · ' + overlay + voice + (row.replace ? ' · 建议换镜' : '')));
          });
        }
        if (audit.nearest) {
          const neighbor = groups.all.find(entry => entry.item.file === audit.nearest);
          box.append(create('p', '', '取材最接近 · ' + (neighbor ?
            title(neighbor.item) + ' · ' + stamp(neighbor.item.file) : audit.nearest)));
          if (neighbor?.item.platform?.state === '驳回') {
            box.append(create('p', '', '该片曾被驳回 · ' + neighbor.item.platform.reason));
          }
        }
        if (audit.batch.shortfall) {
          box.append(create('p', '', '未达目标 · ' + audit.batch.shortfall));
        }
        box.append(create('b', '', '自动选镜记录' + (audit.chosen ? ' · 采用' + audit.chosen : '')));
        audit.batch.attempts.forEach(line => box.append(create('p', '', line)));
        box.append(create('b', '', '本批视频'));
        audit.batch.files.forEach(file => {
          const target = groups.all.find(entry => entry.item.file === file);
          if (target?.item.quality?.inspection) {
            const button = create('button', 'text', '第 ' + target.item.quality.inspection.index + ' 条 · ' + title(target.item));
            button.onclick = () => {
              $('dialog').close();
              mode = 'all';
              clearFilters();
              handlers.select(target.item);
              draw();
              $('recordsBody').classList.add('detailOpen');
              detailOpen = true;
              remember();
            };
            box.append(button);
          }
        });
      }
      [...(item.quality?.blockers || []), ...(item.quality?.warnings || [])].forEach(line =>
        box.append(create('p', '', line)));
      box.append(create('small', '', '本机按素材编号、原片时段与抽样画面估计重复度，不能代替淘宝审核。'));
      dialog('成片质检', box);
    };
    register.onclick = () => {
      const field = create('select');
      field.setAttribute('aria-label', '淘宝审核状态');
      for (const label of ['未送审', '审核中', '通过', '驳回']) {
        field.add(new Option(label, label));
      }
      field.value = result.state;
      const reason = create('textarea');
      reason.maxLength = 300;
      reason.placeholder = '填写淘宝反馈的驳回原因';
      reason.value = result.reason || '';
      const save = create('button', 'primary', '保存登记');
      const info = create('p', '', '请按光合后台实际结果登记。首次通过或驳回会保留，后续登记只更新最新状态。此操作不会提交视频。');
      field.onchange = () => { reason.hidden = field.value !== '驳回'; };
      field.onchange();
      save.onclick = async () => {
        const key = item.file.match(/-([0-9a-f]{32})\.mp4$/)?.[1];
        if (!key || save.disabled) {
          return;
        }
        save.disabled = true;
        try {
          const change = { state: field.value, reason: reason.value, revision: result.revision };
          const updated = await request('/history/' + key + '/review', JSON.stringify(change));
          item.platform = updated;
          if (save.isConnected && $('dialog').open) {
            $('dialog').close();
          }
          if (visible() && chosen?.item === item) {
            draw(true);
          }
          notify('已保存淘宝审核结果');
        } catch (err) {
          info.textContent = err.message;
          save.disabled = false;
        }
      };
      const box = create('div', 'inspectionPanel');
      box.append(info, field, reason, save);
      dialog('登记审核 · ' + title(item), box);
    };
  }
  function init(actions) {
    recordProcess.init();
    handlers = actions;
    restoreView();
    observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const video = entry.target;
        if (entry.isIntersecting && video.isConnected) {
          video.preload = 'metadata';
          video.src = video.dataset.url;
        } else if (video.hasAttribute('src')) {
          video.classList.remove('ready');
          unload(video);
        }
      }
    }, { root: $('recordsRows'), rootMargin: '80px' });
    $('recordsTabs').querySelectorAll('button').forEach(button => {
      button.onclick = () => {
        mode = button.dataset.category;
        clearFilters();
        draw();
      };
    });
    $('recordsQuery').oninput = () => draw();
    $('recordsSource').onchange = () => draw();
    $('reviewStats').onclick = openStats;
    $('recordsRefresh').onclick = actions.reload;
    $('recordsSort').onclick = () => {
      oldest = !oldest;
      draw();
    };
    $('recordsBack').onclick = () => {
      $('recordsPlayer').pause();
      detailOpen = false;
      $('recordsBody').classList.remove('detailOpen');
      $('recordsRows').scrollTop = position;
      remember();
    };
    $('recordsReference').onclick = openBeanCases;
    $('recordsPlayer').addEventListener('timeupdate', followShot);
    $('recordsPlayer').addEventListener('pause', () => {
      if (visible() && !waiting && chosen?.item) {
        remember();
      }
    });
    window.addEventListener('pagehide', () => {
      if (visible()) {
        remember();
      }
    });
  }
  return { init, focusRecord, show, hide, visible, render, loading, error, filtered, duration, approvalRate };
})();
if (typeof module !== 'undefined' && module.exports) {
  module.exports = recordPage;
}
