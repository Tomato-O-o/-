'use strict';

// Only final source rows may seek the player. A planned shot may never have made the cut.
const recordProcess = (() => {
  const list = value => (Array.isArray(value) ? value : []);
  const join = parts => parts.filter(Boolean).join(' · ');
  const seconds = n => (Number.isFinite(n) && n >= 0 ? `${Number(n.toFixed(3))} 秒` : '');
  const order = i => String(i + 1).padStart(2, '0');
  const line = (name, detail, shot) => ({ name, detail, shot });

  function materials(sources) {
    const files = new Map();
    for (const [index, shot] of sources.entries()) {
      const key = shot.assetId || shot.libraryId || JSON.stringify([shot.from, shot.type, shot.name]);
      if (!files.has(key)) {
        files.set(key, { shot, numbers: [] });
      }
      files.get(key).numbers.push(index + 1);
    }
    const rows = [...files.values()].map(({ shot, numbers }) => line(
      shot.name || '未命名素材',
      join([shot.from, shot.type, shot.identity, `第 ${numbers.join('、')} 镜`]),
    ));
    const identified = sources.every(shot => shot.assetId || shot.libraryId);
    return {
      label: '素材', title: '实际入片素材', rows,
      value: files.size && (identified ? `${files.size} 份` : `${files.size} 组`),
      note: identified ? '' : '部分素材缺少编号，按来源、类型和文件名分组。',
    };
  }

  function events(entries) {
    return list(entries).filter(event => event?.title).map(event =>
      line(join([seconds(event.seconds), event.title]), event.detail));
  }

  function planning(trace) {
    const log = events(trace.events);
    const inputs = list(trace.inputs);
    const rows = [...log];
    for (const skipped of list(trace.filtered)) {
      rows.push(line(inputs[skipped.source]?.name || '已过滤素材', skipped.reason));
    }
    for (const reason of list(trace.search?.excluded)) {
      rows.push(line('已排除', reason));
    }
    const plan = list(trace.plan);
    const names = [...inputs.map(input => input.name), ...list(trace.added)];
    return [
      {
        label: '选镜', title: '选镜与规划记录', rows,
        value: log.length ? `${log.length} 条` : rows.length && '有记录',
        note: trace.goal,
      },
      {
        label: '分镜', title: '分镜方案', value: plan.length && `${plan.length} 镜`,
        note: plan.length ? '这里是规划顺序，实际用镜见「剪辑」。' : '',
        rows: plan.map((shot, index) => line(
          join([order(index), shot.role || '分镜', seconds(shot.duration)]),
          join([shot.prompt || shot.generated ? '计划用图' : names[shot.source],
            shot.description, shot.text]),
        )),
      },
    ];
  }

  function editing(sources, exported, range, transitions) {
    const aligned = exported.length === sources.length;
    const rows = sources.map((shot, index) => {
      const edit = aligned ? exported[index] : null;
      const transition = index > 0 && transitions.find(([key]) => key === edit?.transition)?.[1];
      const valid = Boolean(seconds(shot.start)) && Number.isFinite(shot.end) && shot.end > shot.start;
      const timing = valid && `${shot.start}–${seconds(shot.end)}`;
      return line(join([order(index), timing, edit?.role]),
        join([shot.name, range(shot), shot.speed > 0 && `${shot.speed}×`, transition]),
        valid ? index : undefined);
    });
    return {
      label: '剪辑', title: '逐镜剪辑', rows, value: rows.length && `${rows.length} 镜`,
      note: rows.some(row => row.shot !== undefined) ? '点击镜头，定位到成片中的对应画面。' : '',
    };
  }

  function sound(record, exported) {
    const voice = record.voiced ? '有配音' : '无配音';
    const audio = typeof record.voiced === 'boolean' ? voice : '';
    const rows = [];
    if (audio) {
      rows.push(line('配音', audio));
    }
    if (list(record.interpolated).length) {
      rows.push(line('补帧', `第 ${record.interpolated.join('、')} 镜`));
    }
    if (record.animated) {
      rows.push(line('画面', '使用本机动画处理'));
    }
    exported.forEach((shot, index) => {
      if (shot.text) {
        rows.push(line(`第 ${index + 1} 镜文案`, shot.text));
      }
    });
    return { label: '声画', title: '声音与画面', rows, value: audio || (rows.length && '有记录') };
  }

  function output(item, record) {
    const length = seconds(record.actualSeconds);
    const elapsed = seconds(record.renderSeconds);
    const rows = [line(item.file, join([length, record.ratio, item.size > 0 &&
      `${(item.size / 1048576).toFixed(1)} MB`]))];
    if (elapsed) {
      rows.push(line('渲染阶段耗时', elapsed));
    }
    if (record.review) {
      rows.push(line('成片核对', record.review));
    }
    rows.push(...events(record.timeline));
    return { label: '导出', title: '导出记录', value: length || '有文件', rows };
  }

  function inspection({ quality: savedQuality, platform }) {
    const quality = savedQuality || {};
    const audit = quality.inspection;
    const blocked = list(quality.blockers);
    const rejected = platform?.state === '驳回';
    const rows = blocked.map(reason => line('未通过原因', reason));
    if (audit) {
      const facts = [
        Number.isFinite(audit.share) && `单一原片最高占比 ${audit.share}%`,
        Number.isFinite(audit.overlap) && `最高取材重叠 ${audit.overlap}%`,
        Number.isFinite(audit.history) && `对比 ${audit.history} 条记录`,
      ];
      rows.push(line(quality.status || '本机检查', join(facts)));
    }
    for (const warning of list(quality.warnings)) {
      rows.push(line('提醒', warning));
    }
    if (platform?.state) {
      rows.push(line('淘宝审核', join([platform.state, rejected && platform.reason])));
    }
    let value = audit ? '已记录' : '';
    if (audit && quality.status === '本机初检通过') {
      value = '通过';
    }
    if (blocked.length) {
      value = '未通过';
    }
    return {
      label: '初检', title: '本机初检与审核', rows, value,
      issue: blocked.length > 0 || rejected,
      note: audit ? '' : '这条成片没有保存新版自动初检报告。',
    };
  }

  function steps(item, record, range, transitions) {
    const sources = list(item.sources);
    const exported = list(record.export);
    return [
      materials(sources),
      ...planning(record.planning || {}),
      editing(sources, exported, range, transitions),
      sound(record, exported),
      output(item, record),
      inspection(item),
    ];
  }

  let current;
  let active = -1;

  function follow(index) {
    if (active < 0) {
      return;
    }
    const body = $('recordStepBody');
    body.querySelector('[aria-current]')?.removeAttribute('aria-current');
    body.querySelector(`[data-shot="${index}"]`)?.setAttribute('aria-current', 'true');
  }

  function close(restore = false) {
    const trigger = $('recordSteps').querySelector('[aria-expanded=true]');
    trigger?.setAttribute('aria-expanded', 'false');
    $('recordStepDetail').hidden = true;
    $('recordStepBody').replaceChildren();
    active = -1;
    if (restore) {
      trigger?.focus({ preventScroll: true });
    }
  }

  function clear() {
    current?.controller.abort();
    close();
    current = null;
    $('recordSteps').hidden = true;
    $('recordSteps').replaceChildren();
  }

  function detail(view) {
    const step = view.data[active];
    const body = $('recordStepBody');
    $('recordStepName').textContent = `${order(active)}  ${step.title}`;
    body.replaceChildren();
    const feedback = create('div', 'stepNote');
    feedback.setAttribute('role', 'status');
    if (view.error) {
      const retry = create('button', 'text', '重试');
      retry.onclick = () => {
        $('recordSteps').querySelector('[aria-expanded=true]').focus();
        read(view);
      };
      feedback.append('制作记录读取失败，仅显示成片列表中的信息。', retry);
    } else if (view.loading) {
      feedback.textContent = '正在读取制作记录…';
    } else if (!step.rows.length && !step.note) {
      feedback.textContent = '这条成片未保留此步骤的详细记录。';
    }
    if (feedback.hasChildNodes()) {
      body.append(feedback);
    }
    if (step.note) {
      body.append(create('div', 'stepNote', step.note));
    }
    for (const row of step.rows) {
      const seekable = Number.isInteger(row.shot);
      const node = create(seekable ? 'button' : 'div', 'stepLine');
      node.append(create('strong', '', row.name));
      if (row.detail) {
        node.append(create('small', '', row.detail));
      }
      if (seekable) {
        node.type = 'button';
        node.dataset.shot = row.shot;
        node.append(icon('player-play'));
        node.onclick = () => view.seek(row.shot);
      }
      body.append(node);
    }
    body.scrollTop = 0;
    $('recordStepDetail').hidden = false;
    follow(sourceCompare.indexAt(view.item.sources || [], $('recordsPlayer').currentTime));
  }

  function paint(view) {
    if (view !== current) {
      return;
    }
    const strip = $('recordSteps');
    const buttons = strip.querySelectorAll('button');
    view.data.forEach((step, index) => {
      const el = buttons[index] || create('button', 'stepButton');
      const missing = view.loading ? '读取中' : '未记录';
      const summary = step.value || (view.error ? '可重试' : missing);
      el.type = 'button';
      el.classList.toggle('stepIssue', Boolean(step.issue));
      el.classList.toggle('stepMissing', !step.value);
      el.setAttribute('aria-controls', 'recordStepDetail');
      el.setAttribute('aria-expanded', String(active === index));
      el.title = `${step.title} · ${summary}`;
      el.setAttribute('aria-label', `第 ${index + 1} 步，${step.label}，${summary}`);
      el.replaceChildren(create('span', 'stepNumber', index + 1),
        create('span', 'stepLabel', step.label), create('small', '', summary));
      el.onclick = () => {
        if (active === index) {
          close();
          return;
        }
        close();
        active = index;
        el.setAttribute('aria-expanded', 'true');
        detail(view);
      };
      if (!el.parentElement) {
        if (index > 0) {
          strip.append(icon('arrow-right'));
        }
        strip.append(el);
      }
    });
    strip.hidden = false;
    if (active >= 0) {
      detail(view);
    }
  }

  async function read(view) {
    view.error = false;
    view.loading = true;
    paint(view);
    const signal = AbortSignal.any([view.controller.signal, AbortSignal.timeout(10000)]);
    try {
      const response = await fetch(`/history/${view.key}/workflow`, { signal, cache: 'no-store' });
      if (!response.ok) {
        throw new Error('读取失败');
      }
      const data = await response.json();
      if (!data || typeof data !== 'object' || Array.isArray(data)) {
        throw new Error('记录无效');
      }
      if (view !== current) {
        return;
      }
      view.data = steps(view.item, data, sourceCompare.range, transitionChoices);
    } catch {
      view.error = true;
    }
    view.loading = false;
    paint(view);
  }

  function show(item, seek) {
    if (current?.item === item && current.platform === item.platform) {
      current.seek = seek;
      return;
    }
    clear();
    const key = item.file.match(/-([0-9a-f]{32})\.mp4$/)?.[1];
    const data = steps(item, {}, sourceCompare.range, transitionChoices);
    current = { item, seek, key, data, platform: item.platform, controller: new AbortController() };
    if (key) {
      read(current);
    } else {
      paint(current);
    }
  }

  function init() {
    $('closeRecordStep').onclick = () => close(true);
    $('recordsPage').addEventListener('keydown', event => {
      if (event.key === 'Escape' && active >= 0 && !document.fullscreenElement) {
        event.preventDefault();
        close(true);
      }
    });
  }

  return { init, clear, show, follow, steps };
})();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = recordProcess;
}
