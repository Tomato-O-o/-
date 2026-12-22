'use strict';

// Use the final source log, never a planning candidate or a matching filename alone.
const sourceCompare = (() => {
  const validId = id => typeof id === 'string' && /^[a-f0-9]{64}$/.test(id);
  const libraryShot = s => s.from === '素材库';
  const seconds = n => Number(n.toFixed(3)) + ' 秒';
  const range = s => {
    if (s.type === '图片') {
      return '静态图片';
    }
    if (Number.isFinite(s.inPoint) && Number.isFinite(s.outPoint) && s.outPoint > s.inPoint) {
      return '原片 ' + s.inPoint + '–' + seconds(s.outPoint);
    }
    return Number.isFinite(s.anchor) ? '参考点约 ' + seconds(s.anchor) : '无取用区间';
  };
  function groups(sources) {
    const files = new Map();
    sources.forEach((s, i) => {
      if (!libraryShot(s)) {
        return;
      }
      const key = s.assetId || s.type + '/' + s.name;
      if (!files.has(key)) {
        files.set(key, { key, name: s.name, shots: [], duration: 0 });
      }
      const group = files.get(key);
      group.shots.push(i);
      group.duration += Math.max(0, s.end - s.start);
    });
    return [...files.values()];
  }
  function shortText(files, count) {
    const used = files.reduce((sum, file) => sum + file.shots.length, 0);
    const duration = files.reduce((sum, file) => sum + file.duration, 0);
    return '素材库 ' + used + '/' + count + ' 镜 · ' + seconds(duration);
  }
  function indexAt(list, time) {
    if (!list.length) {
      return -1;
    }
    const index = list.findIndex(s => time >= s.start && time < s.end);
    return index >= 0 ? index : time >= list.at(-1).end ? list.length - 1 : 0;
  }
  function position(s, time) {
    if (!Number.isFinite(s.inPoint) || !Number.isFinite(s.outPoint) ||
        s.outPoint <= s.inPoint || s.inPoint < 0 || s.end <= s.start) {
      return null;
    }
    const speed = Number.isFinite(s.speed) && s.speed > 0 ? s.speed :
      (s.outPoint - s.inPoint) / (s.end - s.start);
    const target = s.inPoint + Math.max(0, Math.min(time, s.end) - s.start) * speed;
    const limit = Math.max(s.inPoint, s.outPoint - .025);
    return { time: Math.min(target, limit), speed, hold: target >= limit };
  }
  function resolve(s, catalog) {
    if (!libraryShot(s)) {
      return { problem: '本镜使用' + s.from + s.type + '，没有使用素材库。' };
    }
    if (validId(s.assetId)) {
      return { id: s.assetId };
    }
    if (s.assetId) {
      return { problem: '素材编号无效，无法核实原文件。' };
    }
    if (!catalog) {
      return { problem: '旧片缺少素材编号，正在核对库内文件名…' };
    }
    const matches = catalog.filter(item => item.name === s.name && item.video === (s.type === '视频'));
    if (matches.length > 1) {
      return { problem: '库中存在同名文件，无法确认原片。' };
    }
    const item = matches[0];
    return !item || item.archived || !validId(item.id) ?
      { problem: '旧片缺少编号，未找到可用的同名素材。' } : { id: item.id, candidate: true };
  }
  function summary(root, item, player) {
    root.replaceChildren();
    player.ontimeupdate = null;
    if (!item) {
      return;
    }
    const list = item.sources || [];
    const files = groups(list);
    if (!files.length) {
      root.append(create('small', '', list.length ? '本片未使用素材库' : '旧片缺少来源记录，无法判断是否使用素材库'));
      originalLog.addButton(root, item);
      return;
    }
    const description = create('div', 'usageCopy');
    const names = create('strong', '', files.map(f => f.name).join('、'));
    names.title = names.textContent;
    const line = create('small');
    description.append(names, line);
    const compare = create('button', 'compareAction', '对比原片');
    compare.prepend(icon('replace'));
    const update = () => {
      const index = indexAt(list, player.currentTime);
      const shot = list[index];
      line.textContent = shortText(files, list.length) + '　·　第' + (index + 1) +
        '镜 ' + (libraryShot(shot) ? (files.length > 1 ? shot.name : range(shot)) : shot.from + shot.type);
    };
    player.ontimeupdate = update;
    update();
    compare.onclick = () => open(item, player.currentTime);
    root.append(description, compare);
    originalLog.addButton(root, item);
  }
  function entry(root, item) {
    const list = item.sources || [];
    const files = groups(list);
    if (!files.length) {
      originalLog.addButton(root, item);
      return;
    }
    const bar = create('div', 'compareEntry');
    originalLog.addButton(bar, item);
    const link = create('button', 'compareAction', '对比原片');
    link.onclick = () => open(item);
    bar.append(link, create('span', '', shortText(files, list.length) + ' · ' + files.map(f => f.name).join('、')));
    root.append(bar);
  }

  function open(item, start = 0) {
    const list = item.sources || [];
    const files = groups(list);
    const panel = $('comparison');
    if (!files.length || !item.file || panel.open) {
      return;
    }
    document.querySelectorAll('video').forEach(video => video.pause());
    const original = $('originalClip');
    const edited = $('editedClip');
    const still = $('originalStill');
    const missing = $('originalMissing');
    const toggle = $('syncPlay');
    const solo = $('watchOriginal');
    const link = $('sourceLink');
    const hint = $('compareHint');
    const shots = $('compareShots');
    const catalogHeader = $('usedFiles');
    const events = new AbortController();
    const on = (target, name, handler) => target.addEventListener(name, handler, { signal: events.signal });
    const buttons = [];
    const filters = [];
    let index = -1;
    let sourceId = '';
    let catalog = null;
    let standalone = false;
    let failed = false;
    let frame = 0;
    let lastCorrection = 0;
    let pendingTime = null;
    const first = indexAt(list, start);
    const initial = first >= 0 && libraryShot(list[first]) ? first : files[0].shots[0];
    const initialTime = first === initial && start < list[initial].end ? start : list[initial].start;
    $('compareBrief').textContent = [item.title || item.trace?.goal, files.length + ' 份库内素材',
      shortText(files, list.length)].filter(Boolean).join('　·　');
    const heading = create('div', 'originalHeading');
    heading.append(create('h3', '', '实际使用的库内素材'));
    originalLog.addButton(heading, item);
    catalogHeader.replaceChildren(heading);
    shots.replaceChildren();
    $('editedDuration').textContent = seconds(list.at(-1).end);
    $('originalDuration').textContent = '';
    original.muted = true;
    original.controls = false;
    original.hidden = true;
    still.hidden = true;
    link.hidden = true;
    hint.textContent = '';
    const stop = () => {
      clearTimeout(frame);
      original.pause();
      toggle.textContent = '联动播放';
    };
    const unavailable = reason => {
      original.pause();
      original.hidden = true;
      still.hidden = true;
      missing.hidden = false;
      missing.textContent = reason;
      link.hidden = true;
      solo.disabled = true;
      $('originalDuration').textContent = '';
    };
    const markFailure = () => {
      failed = true;
      unavailable('原文件已移动、已移出素材库或浏览器无法解码。请按文件名核对。');
      hint.textContent = '本镜只能查看成片，原文件名和剪辑记录仍保留。';
    };
    const showShot = next => {
      index = next;
      const shot = list[index];
      const match = resolve(shot, catalog);
      buttons.forEach((b, i) => b.setAttribute('aria-pressed', String(i === index)));
      filters.forEach((b, i) => b.setAttribute('aria-pressed', String(files[i].shots.includes(index))));
      const chosen = buttons[index];
      if (chosen.offsetTop < shots.scrollTop || chosen.offsetTop + chosen.offsetHeight > shots.scrollTop + shots.clientHeight) {
        shots.scrollTop = Math.max(0, chosen.offsetTop - 8);
      }
      $('editedLabel').textContent = '第 ' + (index + 1) + ' 镜　' + shot.start + '–' + seconds(shot.end);
      $('editedRange').textContent = [shot.from + shot.type, shot.identity,
        shot.speed && shot.speed !== 1 ? '变速 ' + shot.speed + '×' : ''].filter(Boolean).join(' · ');
      $('originalFile').textContent = shot.name;
      $('originalRange').textContent = libraryShot(shot) ? range(shot) : shot.from + shot.type;
      if (sourceId !== match.id) {
        sourceId = match.id;
        failed = false;
        original.pause();
        original.removeAttribute('src');
        original.load();
        still.removeAttribute('src');
        $('originalDuration').textContent = '';
        if (sourceId) {
          link.href = '/library/' + sourceId + '/media';
          if (shot.type === '图片') {
            still.src = link.href;
          } else {
            original.src = link.href;
          }
        }
      }
      if (!match.id || failed) {
        if (failed) {
          markFailure();
        } else {
          unavailable(match.problem);
          hint.textContent = '按右侧成片时间播放，素材库镜头会自动显示原片。';
        }
        return;
      }
      missing.hidden = true;
      link.hidden = false;
      original.hidden = shot.type !== '视频';
      still.hidden = !original.hidden;
      solo.disabled = original.hidden;
      const approx = position(shot, shot.start) === null;
      hint.textContent = match.candidate ? '旧片仅按文件名找到同名候选，无法确认原件。只显示参考位置，不做精确联动。' :
        original.hidden ? '左侧为素材库原图，可与成片的裁切和字幕对照。' :
          approx ? '旧记录没有完整取用区间，仅定位到选镜参考点。' :
            '播放或拖动成片时，原片按剪辑记录跟随。联动时只播放成片声音。';
      if (!original.hidden && (match.candidate || approx)) {
        original.pause();
        original.currentTime = Math.max(0, shot.anchor || 0);
      }
    };
    const follow = (force = false) => {
      if (standalone || !panel.open || pendingTime !== null) {
        return;
      }
      const next = indexAt(list, edited.currentTime);
      const switched = next !== index;
      if (switched) {
        showShot(next);
      }
      const shot = list[index];
      if (original.hidden || !validId(shot.assetId) || original.readyState < 1) {
        return;
      }
      const match = position(shot, edited.currentTime);
      if (!match) {
        return;
      }
      const drift = match.time - original.currentTime;
      const now = performance.now();
      const jump = switched || force || (!original.seeking && Math.abs(drift) > .18 && now - lastCorrection > 300);
      const adjustment = jump || Math.abs(drift) < .04 ? 0 : Math.max(-.25, Math.min(.25, drift * 2));
      const rate = Math.min(4, Math.max(.25, edited.playbackRate * match.speed + Math.round(adjustment * 20) / 20));
      if (original.playbackRate !== rate) {
        original.playbackRate = rate;
      }
      if (jump && Math.abs(drift) > .005) {
        lastCorrection = now;
        original.currentTime = match.time;
      }
      if (edited.paused || edited.seeking || edited.readyState < 3 || match.hold) {
        original.pause();
      } else if (original.paused) {
        original.play().catch(error => {
          if (error.name !== 'AbortError' && !standalone && panel.open) {
            original.pause();
            edited.pause();
            hint.textContent = '原片暂时无法播放，请点击联动播放重试。';
          }
        });
      }
    };
    const tick = () => {
      follow();
      if (!edited.paused && panel.open) {
        frame = setTimeout(tick, 33);
      }
    };
    const pair = () => {
      if (standalone) {
        standalone = false;
        original.pause();
        original.controls = false;
        original.muted = true;
        showShot(index);
      }
    };
    const go = (n, time = list[n].start) => {
      pair();
      edited.pause();
      stop();
      showShot(n);
      if (!edited.readyState) {
        pendingTime = time;
      } else {
        edited.currentTime = time;
        follow(true);
      }
    };
    files.forEach(file => {
      const b = create('button', 'fileButton');
      const id = validId(file.key) ? ' · 编号 ' + file.key.slice(0, 8) : ' · 旧记录';
      b.append(create('b', '', file.name), create('small', '',
        file.shots.length + ' 镜 · 成片占 ' + seconds(file.duration) + id));
      b.title = file.name + '　' + file.key;
      b.onclick = () => go(file.shots[0]);
      filters.push(b);
      catalogHeader.append(b);
    });
    list.forEach((shot, i) => {
      const b = create('button', 'shotButton');
      b.append(create('b', '', '第' + (i + 1) + '镜　' + shot.start + '–' + seconds(shot.end)),
        create('small', '', libraryShot(shot) ? shot.name + ' · ' + range(shot) : shot.from + shot.type + ' · ' + shot.name));
      b.onclick = () => go(i);
      buttons.push(b);
      shots.append(b);
    });
    on(original, 'error', () => {
      if (sourceId && original.error && original.hasAttribute('src')) {
        markFailure();
      }
    });
    on(still, 'error', () => {
      if (still.hasAttribute('src')) {
        markFailure();
      }
    });
    const clock = (media, id) => {
      if (Number.isFinite(media.duration) && !media.hidden) {
        $(id).textContent = media.currentTime.toFixed(2) + ' / ' + media.duration.toFixed(2) + ' 秒';
      }
    };
    on(original, 'timeupdate', () => clock(original, 'originalDuration'));
    on(edited, 'timeupdate', () => clock(edited, 'editedDuration'));
    on(original, 'loadedmetadata', () => {
      clock(original, 'originalDuration');
      follow(true);
    });
    on(edited, 'loadedmetadata', () => {
      const time = pendingTime ?? initialTime;
      pendingTime = null;
      edited.currentTime = time;
      follow(true);
    });
    on(edited, 'error', () => {
      stop();
      hint.textContent = '成片文件无法读取，请核对成片记录。';
      toggle.disabled = true;
    });
    on(edited, 'play', () => {
      pair();
      toggle.textContent = '暂停联动';
      clearTimeout(frame);
      tick();
    });
    on(edited, 'seeking', () => {
      pair();
      follow(true);
    });
    on(edited, 'seeked', () => follow(true));
    on(edited, 'timeupdate', () => follow());
    on(edited, 'playing', () => follow(true));
    on(edited, 'pause', () => {
      if (!standalone && edited.paused) {
        stop();
        follow(true);
      }
    });
    on(edited, 'waiting', () => {
      if (!standalone) {
        original.pause();
      }
    });
    on(toggle, 'click', () => {
      if (!edited.paused) {
        edited.pause();
        return;
      }
      pair();
      follow(true);
      edited.play().catch(() => { hint.textContent = '请点击成片播放器继续。'; });
    });
    on(solo, 'click', () => {
      edited.pause();
      stop();
      standalone = true;
      original.controls = true;
      original.muted = false;
      original.playbackRate = 1;
      original.currentTime = 0;
      $('originalRange').textContent = '完整原片 · 原速播放';
      hint.textContent = '正在单独查看完整原片。点击联动播放可回到刚才的成片位置。';
      original.play().catch(() => { hint.textContent = '请点击原片播放器继续。'; });
    });
    on($('endCompare'), 'click', () => panel.close());
    on(panel, 'close', () => {
      events.abort();
      stop();
      edited.pause();
      for (const media of [original, edited]) {
        media.removeAttribute('src');
        media.load();
      }
      still.removeAttribute('src');
      shots.replaceChildren();
      catalogHeader.replaceChildren();
      const address = new URL(location.href);
      if (address.searchParams.has('compare')) {
        address.searchParams.delete('compare');
        window.history.replaceState(null, '', address);
      }
    });
    toggle.disabled = false;
    toggle.textContent = '联动播放';
    panel.showModal();
    edited.src = '/output/' + item.file;
    go(initial, initialTime);
    if (list.some(s => libraryShot(s) && !s.assetId)) {
      request('/library').then(rows => {
        if (!events.signal.aborted) {
          catalog = rows;
          if (!list[index].assetId) {
            showShot(index);
          }
        }
      }).catch(() => {
        if (!events.signal.aborted && !list[index].assetId) {
          unavailable('无法查询素材库，旧片仅保留文件名。');
        }
      });
    }
  }
  return { entry, summary, open, range, groups, indexAt, position, resolve };
})();
if (typeof module !== 'undefined' && module.exports) {
  module.exports = sourceCompare;
}
