'use strict';

const originalLog = (() => {
  const idOf = item => item.file?.match(/-([a-f0-9]{32})\.mp4$/)?.[1];
  const keyOf = row => /^[a-f0-9]{64}$/.test(row.assetId) ? row.assetId : '';
  const seconds = value => Number(value.toFixed(3)) + ' 秒';
  const span = (start, end) => Number(start.toFixed(3)) + '–' + seconds(end);
  const usage = (row, item) => {
    if (item.draft) {
      return row.type;
    }
    const shots = row.shotIndexes.map(i => item.sources[i]).filter(Boolean);
    if (!shots.length) {
      return item.originalsRecorded && item.sources.length ? '本版未使用' : '未找到使用片段';
    }
    const total = shots.reduce((n, shot) => n + (shot.end - shot.start), 0);
    return shots.length + ' 镜' + (Number.isFinite(total) ? ' · 成片占 ' + seconds(total) : '');
  };
  function mediaUrl(row, item) {
    if (item.draft) {
      return row.url;
    }
    if (row.from === '素材库' && keyOf(row)) {
      return '/library/' + row.assetId + '/media';
    }
    if ((row.preserved || (row.from === '示例' && item.originalsRecorded)) &&
        idOf(item) && Number.isInteger(row.slot)) {
      return '/history/' + idOf(item) + '/originals/' + row.slot;
    }
    return '';
  }
  function release() {
    const detail = $('originalDetail');
    const video = detail.querySelector('video');
    if (video) {
      video.pause();
      video.removeAttribute('src');
      video.load();
    }
    detail.replaceChildren();
  }
  function select(row, item, current) {
    release();
    const detail = $('originalDetail');
    for (const button of $('originalRows').children) {
      button.setAttribute('aria-pressed', String(current === button));
    }
    const url = mediaUrl(row, item);
    const top = create('div', 'originalHeading');
    const name = create('strong', '', row.name);
    const info = create('small');
    const link = create('a', '', '打开原文件 ↗');
    link.target = '_blank';
    link.rel = 'noopener';
    link.hidden = true;
    top.append(name, link);
    const frame = create('div', 'originalScreen');
    const video = row.type === '视频';
    const player = create(video ? 'video' : 'img');
    const cuts = create('div', 'originalCuts');
    const describe = parts => {
      info.textContent = [...parts, row.bytes && (row.bytes / 1048576).toFixed(1) + ' MB',
        keyOf(row) && '编号 ' + row.assetId.slice(0, 8)].filter(Boolean).join('　·　');
    };
    const loaded = () => {
      if (video) {
        describe([Number.isFinite(player.duration) && '原片 ' + seconds(player.duration),
          player.videoWidth + ' × ' + player.videoHeight]);
      } else {
        describe([player.naturalWidth + ' × ' + player.naturalHeight]);
      }
      cuts.querySelectorAll('button').forEach(button => { button.disabled = false; });
    };
    describe([row.type]);
    if (url) {
      link.href = url;
      link.hidden = false;
      if (video) {
        player.controls = true;
        player.preload = 'metadata';
        player.playsInline = true;
        player.onloadedmetadata = loaded;
      } else {
        player.alt = row.name;
        player.onload = loaded;
      }
      player.onerror = () => {
        frame.replaceChildren(create('p', '', '原件已移出、文件不可用或浏览器无法预览。'));
        cuts.querySelectorAll('button').forEach(button => { button.disabled = true; });
      };
      frame.append(player);
      player.src = url;
    } else {
      frame.append(create('p', '', row.from === '上传' ? '这次上传未保留原件，仍可查看取材记录。' :
        '未记录可核对的原件地址，仅显示来源信息。'));
    }
    detail.append(top, info, frame);
    if (item.draft) {
      return;
    }
    const title = create('h3', '', row.shotIndexes.length ? '取材记录' : usage(row, item));
    if (video && url && row.shotIndexes.some(i => Number.isFinite(item.sources[i]?.inPoint))) {
      title.append(create('small', '', '　点击镜头定位原片'));
    }
    detail.append(title, cuts);
    for (const i of row.shotIndexes) {
      const shot = item.sources[i];
      if (!shot) {
        continue;
      }
      const canSeek = video && Number.isFinite(shot.inPoint) && Number.isFinite(shot.outPoint);
      const point = canSeek ? '原片 ' + span(shot.inPoint, shot.outPoint) : (video ? '原片时间未记录' : '原图');
      const line = create(canSeek && url ? 'button' : 'div', 'originalCut');
      line.append(create('strong', '', '第 ' + (i + 1) + ' 镜'), create('span', '', point));
      if (Number.isFinite(shot.start) && Number.isFinite(shot.end)) {
        line.append(create('small', '', '成片 ' + span(shot.start, shot.end)));
      }
      if (canSeek && url) {
        line.type = 'button';
        line.title = '定位到原片该镜头';
        line.disabled = true;
        line.onclick = () => {
          player.pause();
          player.currentTime = shot.inPoint;
          [...cuts.children].forEach(node => node.classList.toggle('marked', line === node));
        };
      }
      cuts.append(line);
    }
  }
  function open(item) {
    const rows = item.originals || [];
    const panel = $('originalLog');
    const list = $('originalRows');
    const used = rows.filter(row => row.shotIndexes.length).length;
    const status = item.draft ? '当前选材' : item.originalsRecorded ? '本版使用 ' + used + ' 份' : '旧记录 · 仅显示可核对的来源';
    const added = rows.filter(row => row.supplement).length;
    const breakdown = added ? '选入 ' + (rows.length - added) + ' 份，自动补入 ' + added + ' 份' : '';
    $('logSummary').textContent = [item.title, rows.length + ' 份原素材', breakdown, status]
      .filter(Boolean).join('　·　');
    document.querySelectorAll('video').forEach(player => player.pause());
    list.replaceChildren();
    for (const row of rows) {
      const button = create('button', 'originalRow');
      button.type = 'button';
      const poster = create('span', 'originalThumb', String(row.slot + 1).padStart(2, '0'));
      if (row.from === '素材库' && keyOf(row)) {
        const thumb = create('img');
        thumb.alt = '';
        thumb.loading = 'lazy';
        thumb.onerror = () => thumb.remove();
        thumb.src = '/library/' + row.assetId + '/thumb';
        poster.append(thumb);
      }
      const copy = create('span', 'originalCopy');
      const source = row.supplement && row.selection === '通用片段' ? '自动补入' : row.from;
      const label = [source, row.selection, keyOf(row) && row.assetId.slice(0, 8)].filter(Boolean);
      copy.append(create('strong', '', row.name), create('small', '', label.join(' · ')),
        create('span', '', usage(row, item)));
      button.append(poster, copy);
      button.onclick = () => select(row, item, button);
      list.append(button);
    }
    $('endLog').onclick = () => panel.close();
    panel.onclose = () => {
      release();
      list.replaceChildren();
    };
    if (rows.length) {
      select(rows[0], item, list.firstElementChild);
    } else {
      $('originalDetail').replaceChildren(create('p', '', '这条记录没有可核对的原素材。'));
    }
    panel.showModal();
    list.scrollTop = 0;
  }
  function draft(assets, auto) {
    const originals = assets.map((asset, slot) => ({
      slot, name: asset.name, assetId: asset.id, bytes: asset.bytes || asset.file?.size,
      from: asset.id ? '素材库' : asset.file ? '上传' : '示例',
      selection: asset.companion ? '自动补入' : auto ? '按目标选取' : '',
      supplement: Boolean(asset.companion),
      type: asset.video ? '视频' : '图片', url: asset.url, shotIndexes: [],
    }));
    open({ originals, draft: true });
  }
  function addButton(root, item) {
    if (!idOf(item) || item.originals?.length === 0) {
      return;
    }
    const suffix = item.originals ? ' · ' + item.originals.length + ' 份' : '';
    const button = create('button', 'compareAction logAction', '原素材记录' + suffix);
    button.type = 'button';
    button.onclick = async () => {
      if (item.originals) {
        open(item);
        return;
      }
      button.disabled = true;
      try {
        const rows = await request('/history');
        const saved = rows.find(row => row.file === item.file);
        if (!button.isConnected) {
          return;
        }
        if (saved) {
          open(saved);
        } else {
          notify('找不到这条成片记录。');
        }
      } catch {
        notify('无法读取原素材记录，请稍后重试。');
      } finally {
        button.disabled = false;
      }
    };
    root.append(button);
  }
  return { addButton, open, draft };
})();
