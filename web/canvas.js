'use strict';

// The same read-only graph renders a live job, a saved run or an offline review.
const workflowCanvas = (() => {
  const stages = [
    ['目标与素材', 'folder', /读取素材|按目标选材/],
    ['商品识别', 'photo', /识别商品|识别品类|筛选素材/],
    ['检索与选镜', 'photo-video', /同款|候选|检索|选镜|标签|补查|试剪素材|提取候选镜头/],
    ['购买理由', 'sparkles', /分析商品|卖点/],
    ['分镜与口播', 'clipboard-text', /分镜|顺序|文案|编导/],
    ['AI 补图', 'wand', /补图|生图/],
    ['配音与剪辑', 'scissors', /配音|剪辑|镜素材|镜头|合并|读取分镜/],
    ['成片质检', 'circle-check', /核对成片|抽检|保存来源/],
    ['导出与回看', 'movie', /导出完成/],
  ];
  const element = (tag, cls, value = '') => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = value;
    return node;
  };
  const makeButton = (title, run, cls = '') => {
    const node = element('button', cls, title);
    node.type = 'button';
    node.onclick = run;
    return node;
  };
  const pictogram = name => {
    const node = element('i', '');
    node.style.setProperty('--icon', `url(${location.protocol === 'file:' ? '' : '/web/'}icons/${name}.svg)`);
    return node;
  };
  const seconds = n => Number.isFinite(n) ? `${Number(n.toFixed(2))} 秒` : '';
  const lookup = title => stages.findIndex(([, , re]) => re.test(title));
  const labels = {
    waiting: '等待', passed: '完成', running: '执行中', warning: '待核对',
    failed: '异常', skipped: '跳过', missing: '无记录', blocked: '已阻断',
  };

  function describe(view) {
    const data = view.record || {};
    const trace = view.trace || {};
    const sources = view.sources || [];
    const shots = data.export || trace.plan || [];
    const info = trace.strategy || trace.analysis || {};
    const quality = data.quality || view.quality || {};
    const events = trace.events || [];
    const timeline = data.timeline || view.timeline || [];
    const errors = quality.blockers || [];
    const warnings = quality.warnings || [];
    const log = stages.map(() => []);
    for (const row of events) {
      const index = lookup(row.title);
      log[index < 0 ? 4 : index].push(row);
    }
    for (const row of timeline) {
      log[row.percent >= 97 || /初选|重新选镜|历史成片/.test(row.title) ? 7 : 6].push(row);
    }
    const ids = view.images || [];
    const art = ids.length || trace.additions;
    const completed = Boolean(view.file);
    const failed = view.state === 'error' || trace.state === 'failed';
    let current = lookup(view.status || '');
    if (failed && /^未导出，/.test(view.status)) {
      current = 4;
    } else if (view.rendering || timeline.length) {
      current = (view.percent || timeline.at(-1)?.percent || 0) >= 97 ||
        /初选|重新选镜|历史成片/.test(view.status) ? 7 : 6;
    } else if (view.lookup && !view.id && !completed) {
      current = 2;
    } else if (ids.some(job => ['running', 'unknown', 'failed'].includes(job.state))) {
      current = 5;
    } else if (current < 0) {
      current = Math.max(0, lookup(events.filter(e => e.title !== '规划中断').at(-1)?.title || ''));
    }
    const inputs = trace.inputs || [];
    const statuses = log.map((rows, index) => {
      if (index === 8 && completed) {
        return errors.length || warnings.length ? 'warning' : 'passed';
      }
      if (view.lookup && !view.id && !completed && index < 2) {
        if (index === 0 || trace.lookupProduct) {
          return 'passed';
        }
        return failed ? 'missing' : 'running';
      }
      if (index === current && failed) {
        return 'failed';
      }
      if (index === 5 && !art && (trace.mode === 'off' || data.export)) {
        return 'skipped';
      }
      if (index === current && view.active && !completed) {
        return 'running';
      }
      if (index === 5 && ids.some(job => job.state === 'ready')) {
        return 'passed';
      }
      if (index === 7 && (warnings.length || errors.length)) {
        const missingProof = trace.previewOnly && errors.every(line =>
          /未确认同款|授权未确认|本次为试剪/.test(line));
        return errors.length && !missingProof ? 'failed' : 'warning';
      }
      if (index === 4 && (trace.corrections?.length || errors.some(line => line.startsWith('第')))) {
        return 'warning';
      }
      if (index === 3 && (errors.some(line => /商品|错款|同款/.test(line)) || trace.corrections?.length)) {
        return 'warning';
      }
      if (index === 2 && (/未确认|未能确认|未绑定|未找到|未混入|没有合适/.test(trace.lookup || '') ||
        ['场景示意', '同款待核', '来源待核'].includes(quality.status))) {
        return 'warning';
      }
      if ((index === 1 && trace.search?.product) || (index === 2 && trace.search?.count) ||
        rows.length || (index === 0 && inputs.length && (shots.length || trace.search)) ||
        (index === 4 && trace.plan) || (index === 3 && info.benefit) ||
        (index === 6 && data.export) || (index === 7 && data.review)) {
        return 'passed';
      }
      if (failed) {
        return 'blocked';
      }
      return completed ? 'missing' : 'waiting';
    });
    const subtitles = [
      trace.goal || '输入创作目标',
      trace.search?.product || trace.lookupProduct || trace.category || info.product || trace.lookup ||
        (view.lookup && !view.id ? '解析商品信息' : '品类与重复素材'),
      trace.lookup || (trace.search ? `${trace.search.count} 份参与排序` : '同款与动作筛选'),
      info.benefit || '买家关心的问题',
      shots.length ? `${shots.length} 镜 · ${trace.local ? '人工剪辑单' : '台词与画面'}` : '开场、证据、收尾',
      art ? `${ids.length} 条记录` : (statuses[5] === 'skipped' ? '本次未使用' : '可选步骤'),
      data.export ? `${data.voiced ? '有配音' : '无配音'} · ${seconds(data.actualSeconds)}` : '声音对齐与合成',
      errors[0] || warnings[0] || data.review || '画面、来源与口播',
      quality.status || (completed ? '已保存到本机' : 'MP4 与逐镜来源'),
    ];
    return { trace, data, sources, shots, info, log, inputs, quality, errors, warnings, current,
      completed, statuses, subtitles, failed, timeline };
  }

  function inspectNode(body, index, view, model, go) {
    const { trace, data, inputs, info, statuses, log, sources, shots, errors, warnings } = model;
    const row = (title, detail = '') => {
      if (!title) {
        return;
      }
      const box = element('div', 'graphRow');
      box.append(element('b', '', title));
      if (detail) {
        box.append(element('p', '', detail));
      }
      body.append(box);
    };
    const title = value => body.append(element('h4', '', value));
    const player = () => {
      const video = element('video', 'graphVideo');
      video.controls = true;
      video.preload = 'metadata';
      video.playsInline = true;
      video.src = view.media || '/output/' + view.file;
      video.onerror = () => video.replaceWith(element('p', '', '找不到视频，请检查文件是否完整。'));
      body.append(video);
      return video;
    };
    const jump = (video, i, label) => {
      const source = sources[i];
      const clip = makeButton(label, () => {
        video.currentTime = Number(source.start) + .02;
        video.scrollIntoView({ block: 'nearest' });
        video.play().catch(() => row('请点击播放器继续播放'));
      }, 'clipJump');
      body.append(clip);
    };
    const stateName = statuses[index];
    const tag = element('span', 'nodeFlag', labels[stateName]);
    tag.dataset.phase = stateName;
    const head = element('div', 'inspectTitle');
    head.append(pictogram(stages[index][1]), element('b', '', stages[index][0]), tag);
    body.append(head);
    if (go && view.file && [2, 7, 8].includes(index)) {
      sourceCompare.entry(body, view);
    }
    if (model.failed && model.current === index) {
      row('中断原因', view.status);
    }
    if (stateName === 'missing') {
      row('本片未保留该节点记录', '可到导出节点查看已有来源。');
    }
    if (index === 0) {
      row('创作目标', trace.goal || '填写目标并开始生成，运行记录会在这里更新。');
      row(trace.local ? '本地示范 · 人工标注原片' : trace.model, trace.local ? '使用实拍剪辑单，未调用远程编导。' : '');
      title(`输入素材 · ${inputs.length} 份`);
      inputs.forEach(item => row(item.name, item.origin));
    } else if (index === 1) {
      row('匹配商品', trace.search?.product || trace.lookupProduct);
      row('选材阶段', trace.category || trace.lookup || log[1].at(-1)?.detail);
      row('商品分析结果', info.product || '暂无分析');
      const filtered = trace.filtered || [];
      title(`过滤 ${filtered.length} 份`);
      filtered.forEach(item => row(inputs[item.source]?.name, item.reason));
    } else if (index === 2) {
      if (trace.search) {
        const picked = trace.search.picked ?? trace.search.items.filter(item => item.selected).length;
        row('商品标签筛选', [trace.search.product, trace.search.count + ' 条候选', '入选 ' + picked + ' 条'].filter(Boolean).join(' · '));
      }
      row('选镜范围', trace.lookup || info.sources || (model.failed ? '未选中素材' : '等待选材'));
      for (const source of trace.commonSources || (trace.common ? [trace.common] : [])) {
        row('通用片段 · ' + source.name, source.actions.map(cue =>
          cue.action + ' ' + cue.start + '–' + cue.end + ' 秒').join('、') + '。仅作场景示意。');
      }
      if (trace.previewOnly) {
        row('仅供本机试剪', '同类画面不能证明是同一商品。核实货号和授权后，请在素材库登记并重新生成。');
      }
      if (go && model.failed && view.lookup && !view.id) {
        body.append(makeButton('返回创作台', () => workspace.exitFlow()));
      }
      const list = trace.candidates?.length ? trace.candidates : trace.search?.items || [];
      if (list.length) {
        title('候选与取舍');
      }
      list.forEach(item => {
        const selected = item.selected || trace.added?.includes(item.name);
        const score = Number.isFinite(item.score) ? ` · 匹配分 ${item.score}` : '';
        row(item.name, [selected ? '已入选素材' : '未采用', item.productTags?.join('、')].filter(Boolean).join(' · ') + score);
        if (go && /^[a-f0-9]{64}$/.test(item.id)) {
          const button = makeButton('查看原片', () => {
            const video = element('video', 'graphVideo');
            video.src = `/library/${item.id}/media`;
            video.controls = true;
            video.onerror = () => video.replaceWith(element('p', '', '原片已移出或暂时不可用'));
            button.replaceWith(video);
          });
          body.append(button);
        }
      });
      (trace.inventory || []).forEach(item => row(`#${item.id}　${item.description}`,
        [inputs[item.source]?.name || trace.added?.[item.source - inputs.length], seconds(item.anchor), item.tags].filter(Boolean).join(' · ')));
    } else if (index === 3) {
      row('目标买家', info.buyer);
      row('开场要回答的问题', info.problem);
      row('购买理由', info.benefit);
      row('证据镜头 · 仍需复看', info.evidence || trace.analysis?.proof?.join('、'));
      row('还缺什么', info.missing || '暂无记录');
      if (view.file && sources.length) {
        title('对照成片 · 先看开头，再验卖点');
        const video = player();
        const proof = trace.local && Array.isArray(info.proof) ? info.proof : [];
        const indices = new Set([1, ...proof, sources.length]);
        indices.forEach(n => {
          if (Number.isInteger(n) && sources[n - 1]) {
            jump(video, n - 1, `第${n}镜　${shots[n - 1]?.role || sources[n - 1].type}`);
          }
        });
      }
    } else if (index === 4) {
      row('剪辑思路', trace.polished || trace.draft?.prompt);
      (trace.corrections || []).forEach(text => row('已调整', text));
      errors.filter(text => /台词|文案|描述|商品/.test(text)).forEach(text => row('存量文案复查', text));
      shots.forEach((shot, i) => {
        const before = trace.plan?.[i]?.text;
        row(`${i + 1}　${shot.role || '镜头'}`, [
          before !== undefined && before !== shot.text ? `规划稿　${before}` : '',
          shot.text || '无独立台词', shot.description,
        ].filter(Boolean).join('　/　'));
      });
    } else if (index === 5) {
      row('补图请求', stateName === 'skipped' ? '未调用生图模型' : `规划 ${trace.additions || 0} 张`);
      (view.images || []).forEach(job => row(`第 ${job.index + 1} 镜 · ${job.state}`, job.prompt));
      if (go) {
        body.append(makeButton('查看提示词', () => go('art')));
      }
    } else if (index === 6) {
      row('合成阶段', data.export ? `用时 ${seconds(data.renderSeconds) || '未记录'} · ${data.voiced ? '有配音' : '无配音'}` : view.status);
      if (data.interpolated?.length) {
        row('运动补帧', `第 ${data.interpolated.join('、')} 镜`);
      }
    } else if (index === 7) {
      row('当前结论', model.quality.status || '等待成片检测');
      const audit = model.quality.inspection;
      if (audit) {
        if (audit.variant) {
          row('混剪角度', audit.variant + ' · 同批取材最高重叠 ' + audit.peerOverlap + '%');
        }
        row('单一原片占比', audit.lead ? audit.lead + ' · ' + audit.share + '%' : '无实拍视频');
        row('历史与同批对比', '可比对 ' + audit.history + ' 条，最高取材重叠 ' + audit.overlap +
          '%，片内复用 ' + audit.internal + '%。' + (audit.nearest || ''));
        row('画质保护', audit.fps + ' 帧/秒 · ' +
          (!Number.isInteger(audit.fullFrame) ? audit.protected + ' 镜减少放大' : audit.fullFrame + ' 镜全屏铺满'));
        title('自动选镜与返工' + (audit.chosen ? ' · 采用' + audit.chosen : ''));
        audit.batch.attempts.forEach((line, i) => row('方案 ' + (i + 1), line));
        row('本批结果', '初检通过 ' + audit.batch.accepted + ' / ' + audit.batch.requested +
          ' 条。' + (audit.batch.shortfall || ''));
        row('检查范围', '本机按镜头取材、画面抽样、文字和授权记录筛选，淘宝审核结果需另行登记。');
      }
      errors.forEach(text => row('不通过', text));
      warnings.forEach(text => row('需要人工检查', text));
      if (data.review && !warnings.includes(data.review)) {
        row('画面抽检', data.review);
      }
      if (view.recheck) {
        row('本次人工复看', view.recheck);
      }
      const flagged = new Set();
      [...errors, ...warnings].forEach(message => {
        for (const match of message.matchAll(/第(\d+)镜/g)) {
          const n = Number(match[1]);
          if (sources[n - 1]) {
            flagged.add(n);
          }
        }
      });
      if (view.file && flagged.size) {
        const video = player();
        flagged.forEach(n => jump(video, n - 1, '核对第' + n + '镜'));
      }
      row('复验方法', '关掉声音看产品能否辨认，再听口播是否和当前动作一致。点击导出节点逐镜复查。');
    } else if (view.file) {
      if (trace.previewOnly) {
        row('试剪已保存', '当前没有通过本机初检。请先对比原片，再到第 08 步查看待核验项。');
      }
      const video = player();
      row(model.quality.status || '已保存', `${sources.length} 镜 · 点击镜头定位播放`);
      sources.forEach((source, i) => {
        const point = Number.isFinite(source.inPoint) ?
          `原片 ${source.inPoint}–${source.outPoint}s` : seconds(source.anchor);
        jump(video, i, `${source.start}–${source.end}s　${shots[i]?.role || source.type}`);
        row(shots[i]?.text || source.name, [source.name, point, source.identity].filter(Boolean).join(' · '));
      });
    } else {
      row('等待导出', '生成完成后可逐镜定位、播放与核对来源。');
    }
    if (log[index].length) {
      title(index < 6 ? '执行记录 · 从规划开始计时' : '执行记录 · 从合成开始计时');
      log[index].forEach(item => row([seconds(item.seconds), item.title].filter(Boolean).join('　'), item.detail));
    }
  }

  const sessions = new WeakMap();
  let observer;
  function render(root, view, go, history) {
    observer?.disconnect();
    const model = describe(view);
    const prefs = sessions.get(view) || { zoom: 1, x: 0, y: 0, index: null };
    sessions.set(view, prefs);
    const wrap = element('div', 'graphFrame');
    const plane = element('div', 'graphPlane');
    const board = element('div', 'graphBoard');
    const panel = element('div', 'graphInspect');
    const controls = element('div', 'graphTools');
    const title = element('div', 'graphTitle');
    const subtitle = model.trace.goal || (view.file ? '历史任务 · 部分步骤可能未记录' : '等待新任务');
    title.append(element('strong', '', subtitle));
    const pending = model.statuses.filter(s => ['warning', 'failed'].includes(s)).length;
    const description = model.failed ? '任务中断' : (model.completed ? '已保存' : view.status);
    title.append(element('small', '', [description, pending ? `${pending} 个节点需查看` : ''].filter(Boolean).join(' · ')));
    if (history) {
      title.append(makeButton('切换记录', history));
    }
    const cards = [];
    const pick = (index, manual) => {
      if (manual) {
        prefs.index = index;
      }
      cards.forEach((card, i) => card.setAttribute('aria-pressed', String(i === index)));
      panel.replaceChildren();
      inspectNode(panel, index, view, model, go);
      panel.scrollTop = 0;
    };
    stages.forEach(([name, glyph], index) => {
      const lane = Math.floor(index / 3);
      const column = lane === 1 ? 2 - index % 3 : index % 3;
      const card = makeButton('', () => pick(index, true), 'stepNode');
      card.dataset.phase = model.statuses[index];
      card.style.left = `${column * 252 + 12}px`;
      card.style.top = `${lane * 166 + 10}px`;
      const head = element('span', 'nodeHead');
      head.append(pictogram(glyph), element('b', '', name), element('small', '', `0${index + 1}`));
      const foot = element('span', 'nodeFoot');
      const at = model.log[index][0]?.seconds;
      foot.append(element('span', 'nodeFlag', labels[model.statuses[index]]),
        element('small', '', Number.isFinite(at) ? `+${seconds(at)}` : ''));
      card.append(head, element('span', 'nodeDesc', model.subtitles[index]), foot);
      if (index < 8) {
        const direction = index % 3 === 2 ? 'down' : (lane === 1 ? 'left' : 'right');
        card.append(element('span', `graphWire wire-${direction}`));
      }
      cards.push(card);
      board.append(card);
    });
    const readout = element('span', '');
    let base = 1;
    const update = () => {
      base = Math.min(1.28, (plane.clientWidth - 18) / 720, (plane.clientHeight - 18) / 464);
      const scale = Math.max(.32, base * prefs.zoom);
      const x = Math.max(0, (720 * scale - plane.clientWidth) / 2 + 32);
      const y = Math.max(0, (464 * scale - plane.clientHeight) / 2 + 32);
      prefs.x = Math.min(x, Math.max(-x, prefs.x));
      prefs.y = Math.min(y, Math.max(-y, prefs.y));
      board.style.transform = `translate(${prefs.x}px,${prefs.y}px) scale(${scale})`;
      readout.textContent = `${Math.round(scale * 100)}%`;
    };
    const zoom = factor => {
      prefs.zoom = Math.max(.65, Math.min(3, prefs.zoom * factor));
      update();
    };
    const fit = () => {
      Object.assign(prefs, { zoom: 1, x: 0, y: 0 });
      update();
    };
    controls.append(makeButton('−', () => zoom(.83)), readout, makeButton('＋', () => zoom(1.2)),
      makeButton('适应画布', fit), makeButton('定位问题', () => {
        const problem = model.statuses.indexOf('failed');
        const warning = model.statuses[7] === 'warning' ? 7 : model.statuses.indexOf('warning');
        const index = problem >= 0 ? problem : warning;
        fit();
        pick(index >= 0 ? index : model.current, true);
      }));
    let drag;
    plane.onpointerdown = event => {
      if (!event.target.closest('button') && event.button === 0) {
        drag = { x: event.clientX - prefs.x, y: event.clientY - prefs.y };
        plane.setPointerCapture(event.pointerId);
      }
    };
    plane.onpointermove = event => {
      if (drag && plane.hasPointerCapture(event.pointerId)) {
        prefs.x = event.clientX - drag.x;
        prefs.y = event.clientY - drag.y;
        update();
      }
    };
    plane.onlostpointercapture = () => { drag = null; };
    plane.append(board);
    wrap.append(title, plane, controls, panel);
    const lastScroll = root.querySelector('.graphInspect')?.scrollTop || 0;
    root.replaceChildren(wrap);
    const initial = model.completed ? 8 : model.current;
    pick(prefs.index ?? initial, false);
    if (prefs.index !== null) {
      panel.scrollTop = lastScroll;
    }
    observer = new ResizeObserver(update);
    observer.observe(plane);
    update();
  }
  return { render };
})();
