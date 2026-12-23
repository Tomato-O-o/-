'use strict';

// Expand only broad scene queries. Specific product and SKU searches stay exact.
const sceneFamilies = new Map([
  ['锅', /(?:炒锅|铁锅|煎锅|汤锅|蒸锅|平底锅|不粘锅|砂锅|奶锅|煮锅|炖锅|电饭锅|高压锅|锅具)$/],
  ['碗', /(?:瓷碗|白碗|玻璃碗|小碗|大碗|饭碗|汤碗|料碗|木碗|陶碗|餐碗)$/],
  ['盘子', /(?:餐盘|白盘|瓷盘|玻璃盘|圆盘|碟子|小盘|木盘)$/],
  ['刀', /(?:菜刀|切刀|水果刀|厨刀|餐刀|刀具|小刀|面包刀)$/],
  ['勺子', /(?:汤勺|木勺|铁勺|瓷勺|小勺|汤匙|勺)$/],
  ['肉', /(?:牛肉|羊肉|猪肉|鸡肉|鸭肉|牛羊肉|五花肉|熟肉|生肉|瘦肉|肉块|肉片|肉丝|肉馅|排骨)$/],
  ['手', /^(?:手部|双手|手指|人手)$/],
  ['翻炒', /^(?:锅中翻炒|翻炒食材|大火翻炒|快速翻炒|翻炒均匀)$/],
  ['展示', /展示$/],
  ['试吃', /^(?:品尝|试吃展示|吃肉|咬一口|咬下|尝味)$/],
  ['鸡蛋', /^(?:半颗鸡蛋|煎蛋|水煮蛋|鸡蛋液|荷包蛋|炒鸡蛋|熟鸡蛋|生鸡蛋)$/],
  ['包装', /^(?:包装袋|包装盒|外包装|包装瓶|包装罐|食品包装袋)$/],
  ['包装袋', /^(?:食品包装袋|塑料包装袋|真空包装袋|调料包装袋)$/],
  ['搅拌', /^(?:打发|搅匀|搅拌均匀|混合搅拌)$/],
  ['倒入', /^(?:倒水|倒油|倒入蛋液|倒入调料|倒入食材|倒入碗中|倒入锅中)$/],
  ['切片', /^(?:切成片|切肉片|切薄片|切成薄片)$/],
]);

function sceneSource(row) {
  if (row.manual || row.checked) {
    return row.manual ? '已修正' : '已复核';
  }
  if (row.astra) {
    return row.observed && Object.keys(row.support).length ? 'Astra 与本机' : 'Astra 抽帧';
  }
  return row.multi ? '多帧推测' : '自动推测';
}

function sceneSummary(row) {
  const tools = [];
  const items = [];
  const utensil = /(?:锅|锅铲|碗|盘|勺|勺子|筷子|刀|砧板|案板|杯|杯子|打蛋器|烤箱|滤网|裱花袋|夹子)$/;
  for (const word of row.objects) {
    if (utensil.test(word) && !/^(?:火锅|干锅|刀片|光盘)$/.test(word)) {
      tools.push(word);
    } else {
      items.push(word);
    }
  }
  return [['画面', items], ['工具', tools], ['动作', row.actions]]
    .filter(([, words]) => words.length)
    .map(([name, words]) => name + ' · ' + words.join('、'));
}

function evidenceMatches(row, source, query, action) {
  if (!source) {
    return true;
  }
  if (row.manual || row.checked) {
    return source === 'checked';
  }
  if (!row.observed) {
    return source === (row.astra ? 'astra' : row.multi ? 'multi' : 'basic');
  }
  const words = source === 'astra' ? row.observed : source === 'multi' ? Object.keys(row.support) : [];
  return words.length > 0 && (!action || words.includes(action)) &&
    matchesSceneWords({ objects: words, actions: [] }, query);
}

function matchesSceneWords(row, query) {
  const words = query.trim().toLowerCase().split(/[，、,\s]+/).filter(Boolean);
  if (!words.length) {
    return true;
  }
  const labels = [...row.objects, ...row.actions].map(word => word.toLowerCase());
  return words.every(word => labels.includes(word) ||
    (sceneFamilies.has(word) && labels.some(label => sceneFamilies.get(word).test(label))));
}

function needsProductReview(item) {
  return item.category === '待确认' && !item.productTags?.length &&
    ['uncertain', 'unknown', 'invalid', 'changed', 'skipped'].includes(item.astra?.state);
}

function intakeSummary(item) {
  const intake = item.suitability?.intake;
  if (item.archived || !item.video || !item.usage || !intake) {
    return [];
  }
  const { frames, proof, issues, otherZoom, stage } = intake;
  const lines = [`入库质检 · ${stage}`];
  if (frames.count) {
    lines.push(`抽帧 ${frames.count} 张，细节偏弱 ${frames.soft} 张，相似 ${frames.similar} 对`);
  }
  if (otherZoom) {
    lines.push(`3:4 铺满预计最少放大 ${otherZoom} 倍，连续合格采样点最多 ${intake.otherAdjacent} 个`);
  }
  if (issues.length) {
    lines.push(issues.join('，'));
  }
  const traits = [proof.form, proof.role, proof.colour].filter(Boolean);
  if (traits.length) {
    lines.push(`商品线索 · ${traits.join(' · ')}`);
  }
  if (proof.view) {
    lines.push(`可核对 · ${proof.view}（${proof.via.join('、')}）`);
    lines.push(`不能据此承诺${proof.limit}。建议补拍${proof.retake}。`);
  }
  if (proof.sensitive?.length) {
    lines.push(`原片提及「${proof.sensitive.join('、')}」，使用前需核实`);
  }
  return lines;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    matchesSceneWords, needsProductReview, sceneSummary, evidenceMatches, sceneSource, intakeSummary,
  };
}

function createLibraryPage() {
  const page = $('libraryPage');
  const visible = () => !page.hidden;
  const toolbar = $('libraryTools');
  const status = $('libraryStatus');
  const report = $('libraryReport');
  const tree = $('libraryTree');
  const filters = $('libraryFilters');
  const browser = $('libraryLayout');
  const list = $('libraryGrid');
  const inspector = $('libraryInspector');
  const note = $('libraryNote');
  const astraBar = $('astraBar');
  const astraToggle = $('astraToggle');
  let astraTimer;
  let astraSequence = 0;
  let astraPaused = false;
  const astraState = {
    queued: '待核验', sampling: '正在抽帧', sending: '正在核验', recognized: '高把握',
    uncertain: '待确认', invalid: '返回异常', unknown: '结果未知', skipped: '已跳过', changed: '保留本机标签',
  };
  async function updateAstra(control) {
    clearTimeout(astraTimer);
    astraSequence += 1;
    const current = astraSequence;
    astraToggle.disabled = true;
    try {
      const state = control === undefined ? await request('/library/astra/status') :
        await request('/library/astra/control', JSON.stringify({ paused: control }));
      if (current !== astraSequence || !visible()) {
        return;
      }
      astraBar.hidden = !state.total;
      astraPaused = state.paused;
      const pending = state.pending;
      const done = state.total - pending;
      const counts = state.counts;
      const exceptions = ['invalid', 'unknown', 'skipped', 'changed'].reduce((sum, key) => sum + (counts[key] || 0), 0);
      const phase = astraPaused ? '已暂停' : pending ? '核验中' : '已处理';
      const label = [phase + ' ' + done + ' / ' + state.total, 'Astra 高把握 ' + (counts.recognized || 0),
        'Astra 待确认 ' + (counts.uncertain || 0), '异常或跳过 ' + exceptions, '已请求 ' + state.sent + ' 次'];
      if (state.reason) {
        label.push(state.reason);
      }
      $('astraSummary').textContent = label.join('　');
      $('astraProgress').max = state.total || 1;
      $('astraProgress').value = done;
      astraToggle.hidden = !pending;
      astraToggle.textContent = astraPaused ? '继续核验' : '暂停核验';
      astraToggle.title = '暂停后不再发出新请求，已发送的请求会继续处理。';
    } catch (error) {
      if (current === astraSequence) {
        astraBar.hidden = false;
        astraToggle.hidden = true;
        $('astraSummary').textContent = error.message || '无法读取核验进度';
      }
    } finally {
      if (current === astraSequence && visible()) {
        astraToggle.disabled = false;
        astraTimer = setTimeout(updateAstra, 8000);
      }
    }
  }
  astraToggle.onclick = () => updateAstra(!astraPaused);
  $('astraRefresh').onclick = () => $('libraryRefresh').click();
  const select = $('libraryApply');
  let focusId = '';
  let displayedItem;
  let displayedVersion = '';
  let running = false;
  let analyzingId = '';
  let savedTop = 0;
  const upload = create('input');
  let importRevision = 0;
  upload.type = 'file';
  upload.hidden = true;
  upload.multiple = true;
  upload.accept = '.mp4,.mov,.m4v,.webm';
  const scope = create('select', 'intakeScope');
  scope.setAttribute('aria-label', '素材状态');
  let references = null;
  let recent = new Set();
  const find = create('input');
  find.type = 'search';
  find.maxLength = 120;
  find.placeholder = '搜索商品标签、文件或动作';
  find.setAttribute('aria-label', find.placeholder);
  const add = create('button', 'primary', '仅本机入库');
  add.title = '尚无店铺目录时可直接入库，此入口不支持中断续接';
  add.hidden = true;
  add.prepend(icon('upload'));
  const archive = create('button', 'text', '已移出');
  const checked = new Set();
  let archived = false;
  let items = [];
  let matches = null;
  let shown = 36;
  let group = '';
  let category = '';
  let action = '';
  const previewClip = create('video', 'sourcePreview');
  previewClip.controls = true;
  previewClip.preload = 'metadata';
  previewClip.playsInline = true;
  const stopPreview = () => {
    previewClip.pause();
    previewClip.removeAttribute('src');
    previewClip.load();
  };
  const search = create('label', 'librarySearch');
  search.append(icon('search'), find);
  const mode = create('select', 'sceneMode');
  const evidence = create('select', 'sceneMode');
  evidence.setAttribute('aria-label', '片段复核状态');
  evidence.append(new Option('全部片段', ''), new Option('仅看已复核', 'checked'),
    new Option('Astra 抽帧', 'astra'),
    new Option('多帧推测', 'multi'), new Option('基础推测', 'basic'));
  mode.setAttribute('aria-label', '检索范围');
  mode.append(new Option('商品检索', 'product'), new Option('片段检索', 'scene'));

  function segmentUrl(asset, row) {
    // Seek inside the first frame when the rounded cut falls just before it.
    const start = row.start + Math.min(0.01, (row.end - row.start) / 4);
    return asset.url + '#t=' + start.toFixed(4) + ',' + row.end;
  }
  toolbar.append(mode, search, upload, archive, add);
  libraryIntake.indexControl(toolbar);
  function sceneMatch(row, query = find.value) {
    if (mode.value === 'scene' && !evidenceMatches(row, evidence.value, query, action)) {
      return false;
    }
    return matchesSceneWords(row, query) &&
      (!action || mode.value !== 'scene' || row.actions.includes(action));
  }
  const productLabels = item => {
    if (item.productTags?.length) {
      return item.productTags;
    }
    return item.indexState === 'ready' ? [item.category === '待确认' ? '待确认' : '商品待识别'] : [];
  };
  const watcher = libraryIntake.watch(browser, () => items, () => {
    const position = list.scrollTop;
    draw();
    list.scrollTop = position;
  }, note, () => visible() && !running);
  const task = async fn => {
    if (running) {
      return;
    }
    running = true;
    watcher.stop();
    toolbar.inert = true;
    browser.inert = true;
    page.setAttribute('aria-busy', 'true');
    try {
      await fn();
    } catch (error) {
      note.textContent = error.message || '请求失败，请刷新重试。';
    } finally {
      running = false;
      toolbar.inert = false;
      browser.inert = false;
      page.removeAttribute('aria-busy');
      paintAnalysis();
      watcher.schedule();
    }
  };
  const cuts = new Map();
  const cutTray = $('cutTray');
  const updateCuts = () => {
    cutTray.hidden = archived || !cuts.size;
    const chosen = [...cuts.values()];
    const seconds = chosen.reduce((sum, { pick }) => sum + pick.end - pick.start, 0);
    $('cutSummary').textContent = '已选 ' + cuts.size + ' 段 · ' + seconds.toFixed(1) + ' 秒 · 查看顺序';
    $('exportCuts').textContent = cuts.size > 1 ? '按顺序拼接导出' : '导出无声片段';
    $('cutOrder').replaceChildren(create('small', '', '无声 MP4 · 720 × 960 · 保留原画面文字 · 最多 24 段、120 秒'));
    chosen.forEach(({ pick, name, label }, i) => {
      const remove = create('button', 'text', (i + 1) + '. ' + name + '　' + pick.start + 's　' + label + ' ×');
      remove.title = '移除此段';
      remove.onclick = () => {
        cuts.delete(pick.key + '/' + pick.index);
        updateCuts();
      };
      $('cutOrder').append(remove);
    });
    inspector.querySelectorAll('[data-cut]').forEach(button => {
      const picked = cuts.has(button.dataset.cut);
      button.setAttribute('aria-pressed', String(picked));
      button.textContent = picked ? '已选 ✓' : '选此段';
    });
  };
  $('clearCuts').onclick = () => {
    cuts.clear();
    updateCuts();
  };
  $('exportCuts').onclick = () => task(async () => {
    const picks = [...cuts.values()].map(cut => cut.pick);
    note.textContent = '正在本机拼接 ' + picks.length + ' 段画面…';
    const response = await fetch('/library/segments/export', {
      method: 'POST',
      headers: { 'X-Local-Edit': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ picks }),
    });
    if (!response.ok) {
      const error = await response.json();
      throw new Error(typeof error.detail === 'string' ? error.detail : '片段导出失败，请重新选片。');
    }
    const link = create('a');
    link.href = URL.createObjectURL(await response.blob());
    link.download = '剪序-' + picks.length + '段无声画面-' + Date.now() + '.mp4';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    note.textContent = '已生成无声 MP4，已请求浏览器下载。请核对画面中的原有文字。';
  });
  const updateSelection = () => {
    $('libraryActions').hidden = archived;
    $('librarySelected').textContent = checked.size ? '已选 ' + checked.size + ' / 24 份' : '勾选素材带回创作台';
    $('libraryClear').hidden = !checked.size;
    select.disabled = !checked.size;
    select.textContent = state.assets.length && !state.demo ? '替换创作台素材' : '带回创作台';
  };
  $('libraryClear').onclick = () => {
    checked.clear();
    list.querySelectorAll('input:checked').forEach(box => { box.checked = false; });
    updateSelection();
  };
  function coveragePanel(item) {
    const block = create('details', 'astraNote sourceEvidence productCoverage');
    const ratio = create('select', 'coverageRatio');
    ratio.setAttribute('aria-label', '检查成片画幅');
    for (const value of ['9:16', '3:4']) {
      const option = create('option', '', value + ' 全屏');
      option.value = value;
      ratio.append(option);
    }
    const reload = create('button', '', '重新检查');
    reload.type = 'button';
    const result = create('div', 'coverageResult');
    result.setAttribute('aria-live', 'polite');
    let sequence = 0;
    async function refresh() {
      const revision = item.revision;
      const id = ++sequence;
      const active = () => id === sequence && block.isConnected && item.revision === revision;
      reload.disabled = true;
      result.textContent = '正在核对同款、原片和画幅…';
      try {
        const query = new URLSearchParams({ revision, ratio: ratio.value });
        const data = await request('/product-coverage/' + encodeURIComponent(item.id) + '?' + query);
        if (!active()) {
          return;
        }
        const lines = [
          [data.product, data.variant, data.group, data.scope].filter(Boolean).join(' · '),
          `${data.state} · ${data.count} 份候选 · ${data.ready} 份同时有品名、卖点线索和清晰采样`,
          `品名 ${data.identified} · 卖点 ${data.clues} · 清晰 ${data.clear} · 已核对${data.action} ${data.confirmed}`,
          '清晰初筛要求连续两处抽样放大不超过 1.55 倍，逐镜仍需复核。',
          ...(data.available === undefined ? [] : [
            `按原始尺寸 · 无需放大 ${data.native} 份 · 可控制在 1.55 倍内 ${data.possible} 份`,
            `再排除试剪和送审采样 · 三项仍齐全 ${data.available} 份`,
          ]),
          ...(data.capacity === undefined ? [] : [
            `同款可用新段约 ${data.qualifiedSeconds} 秒 · 按 15 秒估算可组合 ${data.capacity} 条`,
            '仅估算素材余量，关键动作与成片仍需逐镜复核。',
            ...data.supplementHints.map(row => '可扩展核对 · ' + row.name + ' · ' + row.reason),
          ]),
          '建议展示' + data.benefit + '。不能据此承诺' + data.limit + '。',
          ...data.gaps,
          '拍摄建议 · ' + data.retake,
        ];
        const reasons = Object.entries(data.excluded).map(([reason, count]) => reason + ' ' + count);
        if (reasons.length) {
          lines.push('未纳入 · ' + reasons.join('，'));
        }
        result.replaceChildren(...lines.map(line => create('p', '', line)));
        if (data.rows.length) {
          const candidates = create('details');
          candidates.append(create('summary', '', '逐条查看原片和缺项'));
          for (const row of data.rows) {
            const missing = [];
            if (row.level) {
              missing.push(row.level + ' · 新段约 ' + row.seconds + ' 秒');
            }
            if (row.size) {
              missing.push(row.size);
              if (row.minimum) {
                missing.push('全屏至少 ' + row.minimum + ' 倍');
              }
              if (row.trialPercent !== null) {
                missing.push('试剪已用 ' + row.trialPercent + '%');
              }
              if (row.clear && !row.fresh) {
                missing.push('清晰采样与历史重合');
              }
            }
            if (!row.identified) {
              missing.push('缺品名证据');
            }
            if (!row.detail) {
              missing.push('缺卖点线索');
            }
            if (!row.quality) {
              missing.push('画质或动态待核对');
            }
            if (row.adjacent < 2) {
              missing.push('连续清晰采样不足');
            }
            if (!row.verified) {
              missing.push(data.action + '待核对');
            }
            candidates.append(create('p', '', row.name + ' · ' + (missing.join('，') || '逐镜核对实拍')));
          }
          result.append(candidates);
        }
      } catch (error) {
        if (active()) {
          result.textContent = error.message || '检查失败，请重试';
        }
      } finally {
        if (active()) {
          reload.disabled = false;
        }
      }
    }
    ratio.onchange = refresh;
    reload.onclick = refresh;
    block.ontoggle = () => {
      if (block.open && !sequence) {
        refresh();
      }
    };
    block.append(create('summary', '', '商品素材完整度 · 查看缺镜和补拍建议'), ratio, reload, result);
    return block;
  }

  function previewItem(item) {
    focusId = item?.id || '';
    list.querySelectorAll('.mediaCard').forEach(card => {
      card.setAttribute('aria-current', String(card.dataset.key === focusId));
    });
    const version = item ? [item.revision, item.indexState, item.archived, item.multiFrame, item.detailedTimeline, item.editorial?.complete, evidence.value,
      analyzingId === item.id, mode.value, action, mode.value === 'scene' ? find.value : ''].join('/') : '';
    if (item && item === displayedItem && version === displayedVersion) {
      return;
    }
    displayedItem = item;
    displayedVersion = version;
    stopPreview();
    inspector.replaceChildren();
    inspector.scrollTop = 0;
    const head = create('div', 'libraryDetailTop');
    head.append(create('h2', '', '素材详情'));
    inspector.append(head);
    if (!item) {
      inspector.append(create('p', 'muted', '选择素材查看原片与引用记录。'));
      return;
    }
    const asset = libraryAsset(item);
    if (!archived) {
      const link = create('a', 'libraryFile', '打开原件 ↗');
      link.href = asset.url;
      link.target = '_blank';
      link.rel = 'noopener';
      head.append(link);
      const frame = create('div', 'libraryFrame');
      const media = item.video ? previewClip : create('img');
      if (!item.video) {
        media.alt = item.name;
      }
      media.onerror = () => {
        if (media.isConnected && media.hasAttribute('src')) {
          note.textContent = '无法预览，请检查原文件是否可用。';
        }
      };
      const hit = mode.value === 'scene' && (find.value.trim() || action || evidence.value) &&
        item.segments?.find(row => sceneMatch(row));
      media.src = hit ? segmentUrl(asset, hit) : asset.url;
      frame.append(media);
      inspector.append(frame);
    }
    const column = create('div');
    const title = create('div', 'shelfTitle', '视频 · ' + item.name);
    if (item.seconds) {
      title.textContent += '　' + item.seconds + ' 秒';
    }
    title.title = title.textContent + ' · 编号 ' + item.id.slice(0, 8);
    const description = create('div', 'intakeInfo');
    if (item.indexState === 'failed') {
      description.append(create('span', 'intakeError', item.indexError));
      const retry = create('button', 'text', '重新识别');
      retry.hidden = archived;
      retry.onclick = () => task(async () => {
        Object.assign(item, await request('/library/' + item.id + '/retry', '{}'));
        draw();
      });
      description.append(retry);
    } else if (libraryIntake.pending(item)) {
      description.append(create('span', 'intakeWorking', item.indexState === 'processing' ? '正在识别画面' : '等待自动整理'));
    } else {
      description.append(create('small', '', '商品标签'));
      productLabels(item).forEach(tag => {
        description.append(create('span', 'intakeLabel', tag));
      });
      const origin = item.canonical_source || item.categorySource || (item.reviewed ? '已核对品类' : '画面推测');
      const form = item.product_form && item.product_form !== '未明确' ? item.product_form : '';
      const summary = [form, origin, item.linked ? '目录索引' : '本机上传'].filter(Boolean);
      description.append(create('small', '', summary.join('　·　')));
      if (item.category === '待确认' && item.productHint) {
        description.append(create('small', '', '可能是' + item.productHint + '，未作为商品标签参与选镜'));
      }
    }
    if (!archived && item.subtitleProduct) {
      const clue = item.subtitleProduct;
      const explanation = {
        applied: '已用于商品检索和选镜', supported: '与原有标签相符',
        candidate: '线索不足，仅供核对', conflict: '与原标签不同，待核对',
        retained: '已保留原有复核结果',
      };
      const block = create('details', 'astraNote subtitleClue');
      const label = clue.reviewMismatch ? '复核标签有分歧' : {
        applied: '字幕已补标', supported: '字幕与标签相符', retained: '字幕提及',
        candidate: '线索待核对', conflict: '标签有分歧',
      }[clue.state] || '字幕提及';
      block.append(create('summary', '', label + ' · ' + clue.name + ' · ' + clue.frames + ' 帧'));
      const reason = clue.recipe && clue.state === 'candidate' ? '可能是原料或配菜，主推商品待核对' :
        (clue.reviewMismatch ? '字幕与复核标签不同，已保留原标签，请对照原片' : explanation[clue.state]);
      block.append(create('p', '', reason + (clue.heard ? ' · 原声也有提及' : '') +
        (clue.conflict ? ' · 同时出现' + clue.conflict : '')));
      const anchors = create('div', 'astraAnchors');
      anchors.append(create('small', '', '查看原片'));
      clue.points.forEach(point => {
        const jump = create('button', 'text', point.time + 's');
        jump.title = point.name + ' · 查看原片第 ' + point.time + ' 秒';
        jump.onclick = () => {
          previewClip.pause();
          if (previewClip.getAttribute('src') !== asset.url || !previewClip.readyState) {
            previewClip.src = asset.url + '#t=' + point.time;
          } else {
            previewClip.currentTime = point.time;
          }
          previewClip.scrollIntoView({ block: 'nearest' });
        };
        anchors.append(jump);
      });
      block.append(anchors);
      column.append(block);
    }
    if (references && !references[item.id]) {
      description.append(create('small', '', '暂无成片引用'));
    }
    const objects = (item.sceneProducts || []).filter(name => !item.productTags?.includes(name));
    if (objects.length) {
      description.append(create('small', '', '画面线索 · ' + objects.join('、')));
    }
    if (item.usage) {
      description.append(create('span', 'intakeLabel', item.usage));
    }
    if (!archived && item.indexState === 'ready' && item.video) {
      if (item.fixedTimeline) {
        description.append(create('small', '', '已保留复核分段'));
      } else if (item.detailedTimeline || (item.multiFrame && item.detailedTimeline === undefined)) {
        description.append(create('span', 'intakeLabel', item.detailedTimeline ? '已精细分段' : '多帧识别'));
      } else if (item.usage) {
        const title = item.detailedTimeline === undefined ? '多帧重识别' : '本机精细分段';
        const analyze = create('button', 'text deepAnalyze', analyzingId === item.id ? '多帧识别中…' : title);
        analyze.disabled = Boolean(analyzingId);
        analyze.title = '重新检测切点，对比段内前、中、后画面。原视频不变。';
        analyze.onclick = async () => {
          if (analyzingId) {
            return;
          }
          if ([...cuts.values()].some(cut => cut.pick.key === item.id)) {
            note.textContent = '这条视频已有选中片段，先导出或移除这些片段再重识别。';
            return;
          }
          analyzingId = item.id;
          analyze.disabled = true;
          analyze.textContent = '多帧识别中…';
          let message;
          try {
            const updated = await request('/library/' + item.id + '/multiframe',
              JSON.stringify({ revision: item.revision }));
            const current = items.find(row => row.id === item.id);
            if (!current || current.revision !== updated.revision) {
              message = '素材状态已更新，请刷新查看。';
            } else {
              Object.assign(current, updated);
              message = item.name + ' 多帧识别完成，共 ' + updated.segments.length + ' 段，自动标签请预览核对。';
            }
          } catch (error) {
            message = error instanceof TypeError ? '连接中断，请先刷新确认识别状态。' : error.message;
          } finally {
            analyzingId = '';
            displayedItem = undefined;
            if (visible()) {
              const top = list.scrollTop;
              draw();
              list.scrollTop = top;
              note.textContent = message;
            }
          }
        };
        description.append(analyze);
      }
    }
    const settings = create('details', 'intakeSettings');
    settings.append(create('summary', '', '管理'));
    const tags = create('input');
    tags.value = item.tags;
    tags.maxLength = 120;
    tags.placeholder = '可选，填写 同款:货号';
    tags.setAttribute('aria-label', item.name + ' 标签');
    tags.disabled = archived;
    const save = create('button', 'text', '保存');
    save.hidden = archived;
    const remove = create('button', 'text', archived ? '恢复' : '移出');
    const write = (move, extra = {}) => task(async () => {
      const change = { tags: tags.value, archived: move ? !archived : archived,
        revision: item.revision, ...extra };
      const updated = await request('/library/' + item.id, JSON.stringify(change));
      item.commonRanges = [];
      if (Object.hasOwn(extra, 'product')) {
        group = '';
        category = '';
        action = '';
        matches = null;
        find.value = '';
      }
      Object.assign(item, updated);
      for (const [id, cut] of cuts) {
        if (cut.pick.key === item.id) {
          cuts.delete(id);
        }
      }
      studio.picked = false;
      if (move) {
        checked.delete(item.id);
        draw();
      } else {
        const position = list.scrollTop;
        draw();
        list.scrollTop = position;
        note.textContent = '已保存 ' + item.name + ' 的标签和片段';
      }
    });
    save.onclick = () => write(false);
    remove.onclick = () => write(true);
    column.append(title, description);
    if (!archived && item.admission) {
      const grade = item.admission;
      const panel = create('div', 'astraNote sourceEvidence admissionSummary');
      panel.append(create('strong', '', '9:16 准入 · ' + grade.level));
      panel.append(create('p', '', grade.reason));
      if (grade.ranges.length) {
        const spans = grade.ranges.slice(0, 3).map(([a, b]) => a + '–' + b + ' 秒');
        panel.append(create('p', '', '待核对的新段 · ' + spans.join('，')));
      }
      column.append(panel);
    }
    if (state.sample?.productCoverage && !archived && item.usage && item.indexState === 'ready') {
      column.append(coveragePanel(item));
    }
    if (!archived && !item.usage && item.importQuality) {
      const { count, soft } = item.importQuality;
      column.append(create('small', '', `入库抽查 ${count} 帧，细节偏弱 ${soft} 帧。`));
    }
    if (!archived && item.usage && item.suitability) {
      const check = item.suitability;
      const block = create('details', 'astraNote sourceEvidence');
      block.open = true;
      block.append(create('summary', '', '智能选材 · 9:16 全屏 · ' + check.state));
      const zoom = check.bestZoom ? ' · 最小预计放大 ' + check.bestZoom + ' 倍' : '';
      block.append(create('p', '', '抽查 ' + check.total + ' 帧 · 尺寸和文字初筛可用 ' +
        check.usable + ' 帧' + zoom));
      const details = ['主体区有字 ' + check.extra + ' 帧', '宣传需核对 ' + check.risk + ' 帧'];
      if (check.registered) {
        details.push('已有送审记录 · 避开 ' + check.used + ' 个采样点');
      }
      block.append(create('small', '', details.join(' · ')));
      intakeSummary(item).forEach((line, index) => {
        const row = create('div');
        row.append(create(index === 0 ? 'p' : 'small', '', line));
        block.append(row);
      });
      const addAnchors = (label, times) => {
        if (!times?.length) {
          return;
        }
        const anchors = create('div', 'astraAnchors');
        anchors.append(create('small', '', label));
        times.forEach(time => {
          const jump = create('button', 'text', time + 's');
          jump.title = '定位到第 ' + time + ' 秒，核对商品和动作';
          jump.onclick = () => {
            previewClip.pause();
            if (!previewClip.readyState || previewClip.getAttribute('src')?.split('#')[0] !== asset.url) {
              previewClip.src = asset.url + '#t=' + time;
            } else {
              previewClip.currentTime = time;
            }
            previewClip.scrollIntoView({ block: 'nearest' });
          };
          anchors.append(jump);
        });
        block.append(anchors);
      };
      addAnchors('查看原片', check.times);
      addAnchors('字幕线索', check.intake?.proof?.times);
      block.append(create('small', '', '按抽帧估算。请核对同款和动作连贯性，实际选镜按成片比例重新判断。'));
      column.append(block);
    }
    if (!archived && item.video && item.usage && item.indexState === 'ready' && state.sample?.localEditorial) {
      const info = item.editorial;
      const evidenceBox = create('details', 'astraNote');
      const status = info ? (info.complete ? '已分析' : '待补分析') : '首次选镜时分析';
      evidenceBox.append(create('summary', '', '原声与画面文字 · ' + status));
      if (info) {
        const audioState = { silent: '无音轨', ready: '未识别出清晰口播',
          unavailable: '本机未安装语音模型', failed: '原声分析失败' };
        evidenceBox.append(create('b', '', '原声转写'),
          create('p', '', info.speech || audioState[info.audio] || '待分析'),
          create('b', '', '文字抽检 · ' + info.count + ' 帧'),
          create('p', '', info.words || (info.ocr === 'ready' ? '未识别到文字' : '文字分析未完成')));
      }
      evidenceBox.append(create('small', '', '在本机分析并保存。这里只展示部分内容，识别结果供选镜参考。'));
      if (!info?.complete) {
        const analyze = create('button', 'text deepAnalyze', '分析原声与画面文字');
        analyze.onclick = async () => {
          if (analyzingId) {
            return;
          }
          const revision = item.revision;
          analyzingId = item.id;
          analyze.disabled = true;
          analyze.textContent = '本机分析中…';
          try {
            const result = await request('/library/' + item.id + '/evidence', JSON.stringify({ revision }));
            const current = items.find(row => row.id === item.id);
            if (current?.revision === revision && !current.archived && current.usage) {
              const { labels, ...editorial } = result;
              if (labels) {
                Object.assign(current, labels);
              }
              current.editorial = editorial;
              if (visible() && focusId === item.id) {
                displayedItem = undefined;
                const position = list.scrollTop;
                draw();
                list.scrollTop = position;
                inspector.querySelector('.sourceEvidence')?.setAttribute('open', '');
              }
            }
          } catch (error) {
            if (visible() && focusId === item.id) {
              note.textContent = error instanceof TypeError ? '连接中断，请刷新后查看分析结果。' : error.message;
            }
          } finally {
            analyzingId = '';
            analyze.disabled = false;
            analyze.textContent = '分析原声与画面文字';
          }
        };
        evidenceBox.append(analyze);
      }
      evidenceBox.classList.add('sourceEvidence');
      column.append(evidenceBox);
    }
    if (!archived && item.astra) {
      const review = item.astra;
      const block = create('details', 'astraNote');
      const confirmed = ['包装复核', '同镜头复核', '字幕复核'].includes(item.categorySource) && item.reviewTimes?.length;
      const candidate = review.product ? ' · 初判 ' + review.product : '';
      block.append(create('summary', '', 'Astra 6.3 · ' + astraState[review.state] + candidate));
      if (confirmed) {
        block.append(create('div', '', '已按' + item.reviewBasis + '复核为“' + item.category + '”。下方可对照本片画面。'));
      } else {
        block.append(create('div', '', review.reason || review.note || '进度在顶部更新，点击“更新列表”查看最新结果。'));
      }
      const points = confirmed ? item.reviewTimes : review.evidence;
      if (points?.length) {
        const anchors = create('div', 'astraAnchors');
        anchors.append(create('small', '', '依据画面'));
        points.forEach(seconds => {
          const jump = create('button', 'text', seconds + 's');
          jump.title = '查看原片第 ' + seconds + ' 秒';
          jump.onclick = () => {
            previewClip.pause();
            if (previewClip.getAttribute('src') !== asset.url || !previewClip.readyState) {
              previewClip.src = asset.url + '#t=' + seconds;
            } else {
              previewClip.currentTime = seconds;
            }
            previewClip.scrollIntoView({ block: 'nearest' });
          };
          anchors.append(jump);
        });
        block.append(anchors);
      }
      if (!confirmed && review.state === 'uncertain') {
        const note = review.note ? review.note + '。' : '';
        block.append(create('div', '', note + '候选仅供参考，未自动设为商品。'));
      } else if (!confirmed && review.state === 'recognized' && item.categorySource !== 'Astra 多帧核验') {
        block.append(create('div', '', '已保留原有商品标签。可在下方核对并修正。'));
      }
      column.append(block);
    } else if (!archived && item.astraAvailable) {
      const block = create('details', 'astraNote');
      block.append(create('summary', '', '用 Astra 6.3 核验此条'));
      block.append(create('div', '', '向 106.52.53.162 发送一张带时间的缩略拼图，可能按量计费。仅高把握结果可补入待确认商品，保留人工修正。'));
      const start = create('button', 'text', '发送拼图并核验一次');
      start.onclick = () => task(async () => {
        const result = await request('/library/' + item.id + '/astra', JSON.stringify({ revision: item.revision }));
        delete item.astraAvailable;
        Object.assign(item, result);
        displayedItem = undefined;
        draw();
        updateAstra();
      });
      block.append(start);
      column.append(block);
    }
    if (!archived && item.indexState === 'ready') {
      const product = create('input');
      product.setAttribute('aria-label', '修正商品名称');
      product.maxLength = 120;
      product.placeholder = '多个商品用空格分开';
      product.title = '可填写多个商品，用空格分开';
      product.value = item.productOverride || item.productTags?.join(' ') || '';
      const apply = create('button', 'text', '修正商品');
      const productArea = mode.value === 'scene' ? settings : column;
      productArea.append(create('small', 'muted', '多个商品以空格分隔，可分别搜索'));
      apply.onclick = () => {
        if (!product.value.trim()) {
          note.textContent = '请填写正确的商品名称，无法判断时填待确认。';
          return;
        }
        write(false, { product: product.value.trim() });
      };
      const controls = create('div', 'sceneFields');
      controls.append(product, apply);
      if (item.productOverride) {
        const restore = create('button', 'text', '撤销修正');
        restore.onclick = () => write(false, { product: '' });
        controls.append(restore);
      }
      productArea.append(controls);
    }
    const links = create('div', 'intakeLinks');
    if (references?.[item.id]) {
      links.append(libraryIntake.references(references[item.id]));
    }
    if (!archived && item.indexState === 'ready' && item.category && !['待确认', '其他'].includes(item.category)) {
      links.append(libraryIntake.similar(item));
    }

    const controls = create('div', 'intakeControls');
    controls.append(tags, save, remove);
    settings.append(controls);
    if (!archived && item.video) {
      const markers = create('div', 'sourceMarkers');
      const points = item.points?.length ? item.points : [{ time: 0, action: '预览' }];
      for (const point of points) {
        if (action && point.action !== action) {
          continue;
        }
        const marker = create('button', 'text', point.action + ' ' + point.time + 's');
        marker.onclick = () => {
          previewClip.hidden = false;
          previewClip.src = libraryAsset(item).url + '#t=' + Math.max(0, point.time - 0.65);
          previewClip.play().catch(() => { note.textContent = '请核对素材文件是否还在原位置。'; });
        };
        markers.append(marker);
      }
      for (const cue of item.commonRanges || []) {
        const jump = create('button', 'text', '通用 · ' + cue.action + ' ' + cue.start + '–' + cue.end + 's');
        jump.onclick = () => {
          previewClip.hidden = false;
          previewClip.src = libraryAsset(item).url + '#t=' + cue.start + ',' + cue.end;
          previewClip.play().catch(() => { note.textContent = '无法预览，请核对原片。'; });
        };
        markers.append(jump);
      }
      const mark = create('button', 'text', '标记通用片段');
      mark.onclick = () => {
        if (column.querySelector('.cueEditor')) {
          column.querySelector('.cueEditor').remove();
          return;
        }
        previewClip.hidden = false;
        previewClip.src = libraryAsset(item).url;
        const editor = create('div', 'cueEditor');
        const field = label => {
          const input = create('input');
          input.placeholder = label;
          input.setAttribute('aria-label', label);
          editor.append(input);
          return input;
        };
        const verb = field('动作名');
        verb.maxLength = 14;
        const point = label => {
          const input = field(label);
          input.type = 'number';
          input.min = '0';
          input.step = '0.01';
          const pick = create('button', 'text', '取当前' + label.slice(0, 2));
          pick.onclick = () => {
            if (previewClip.getAttribute('src')?.split('#')[0] !== libraryAsset(item).url) {
              note.textContent = '请先预览 ' + item.name;
              return;
            }
            input.value = previewClip.currentTime.toFixed(2);
          };
          editor.append(pick);
          return input;
        };
        const start = point('起点秒');
        const end = point('终点秒');
        const submit = create('button', 'text', '保存片段');
        submit.onclick = () => {
          const name = verb.value.trim();
          if (!/^[\p{L}\p{N}_]{1,14}$/u.test(name) || start.value === '' || end.value === '' ||
              Number(start.value) < 0 || Number(end.value) - Number(start.value) < .79999) {
            note.textContent = '请填动作名和起止秒数，片段至少 0.8 秒。';
            return;
          }
          const token = '通用:' + name + '@' + start.value + '-' + end.value;
          const next = [...new Set((tags.value + ' ' + token).trim().split(/\s+/))].join(' ');
          if (next.length > tags.maxLength) {
            note.textContent = '片段与标签合计最多 120 字。';
            return;
          }
          tags.value = next;
          write(false);
        };
        editor.append(submit);
        settings.append(editor);
        note.textContent = '只标记不含其他商品、品牌、功效文字的动作，例如打蛋、洗菜。删除对应通用标签再保存可取消。';
      };
      settings.append(mark);
      const pointsPanel = create('details');
      pointsPanel.open = !item.segments?.length;
      pointsPanel.append(create('summary', '', '动作定位'), markers);
      links.prepend(pointsPanel);
    }
    const stats = [(item.bytes / 1048576).toFixed(1) + ' MB', '编号 ' + item.id.slice(0, 8)];
    if (item.width && item.height) {
      stats.unshift(item.width + ' × ' + item.height);
    }
    description.after(create('small', 'mediaFacts', stats.join('　·　')));
    if (!archived && item.segments?.length) {
      const panel = create('details', 'sceneList');
      panel.open = true;
      const rows = item.segments.map((row, index) => ({ ...row, index }))
        .filter(row => mode.value !== 'scene' || sceneMatch(row));
      const summary = create('summary');
      panel.append(summary);
      if (item.overlay) {
        panel.append(create('div', 'cutWarning', item.overlay));
      }
      const local = create('input');
      local.type = 'search';
      local.placeholder = '点选多个标签，筛选同时出现的片段';
      local.setAttribute('aria-label', '筛选本条视频的片段');
      const groupBox = create('div', 'cutChips');
      const results = create('div', 'cutResults');
      const counts = new Map();
      rows.forEach(row => {
        new Set([...row.actions, ...row.objects]).forEach(word => counts.set(word, (counts.get(word) || 0) + 1));
      });
      const applyFilter = () => {
        let count = 0;
        rows.forEach((row, i) => {
          const visibleRow = sceneMatch(row, local.value);
          results.children[i].hidden = !visibleRow;
          if (visibleRow) {
            count += 1;
          }
        });
        summary.textContent = '可选片段 · ' + count + ' / ' + item.segments.length + ' 段';
        const selected = new Set(local.value.split(/[，、,\s]+/));
        groupBox.querySelectorAll('button').forEach(button => {
          button.setAttribute('aria-pressed', String(selected.has(button.dataset.word)));
        });
        results.scrollTop = 0;
      };
      local.oninput = applyFilter;
      for (const [word, count] of counts) {
        const chip = create('button', 'text', word + ' ' + count);
        chip.dataset.word = word;
        chip.onclick = () => {
          const selected = new Set(local.value.split(/[，、,\s]+/).filter(Boolean));
          if (selected.has(word)) {
            selected.delete(word);
          } else {
            selected.add(word);
          }
          local.value = [...selected].join(' ');
          applyFilter();
        };
        groupBox.append(chip);
      }
      panel.append(local, groupBox, results);
      for (const row of rows) {
        const box = create('div', 'sceneRow');
        const lines = sceneSummary(row);
        const badge = sceneSource(row);
        const jump = create('button', 'text cutJump', '▶ ' + row.start + '–' + row.end + 's · ' + badge);
        for (const line of lines.length ? lines : ['待确认']) {
          jump.append(create('span', '', line));
        }
        if (row.observed) {
          jump.append(create('small', 'cutEvidence', 'Astra ' + row.sampleTime + 's · ' + row.observed.join('、')));
        }
        if (row.support && Object.keys(row.support).length) {
          const proof = Object.entries(row.support).map(([word, count]) => word + ' ' + count + '/3');
          jump.append(create('small', 'cutEvidence', '采样帧命中　' + proof.join('　')));
        }
        jump.onclick = () => {
          previewClip.hidden = false;
          previewClip.src = segmentUrl(asset, row);
          previewClip.play().catch(() => { note.textContent = '请核对原片。'; });
          previewClip.scrollIntoView({ block: 'nearest' });
        };
        const editor = create('details');
        editor.append(create('summary', '', '纠正此段'));
        const fields = create('div', 'sceneFields');
        const field = (title, values) => {
          const input = create('input');
          input.placeholder = title;
          input.setAttribute('aria-label', title);
          input.maxLength = 64;
          input.value = values.join(' ');
          fields.append(input);
          return input;
        };
        const objects = field('物体，空格分隔', row.objects);
        const actions = field('动作，空格分隔', row.actions);
        const saveRow = create('button', 'text', '保存此段');
        const updateRow = restore => write(false, { shot: { index: row.index, start: row.start, end: row.end,
          objects: objects.value, actions: actions.value, restore } });
        saveRow.onclick = () => updateRow(false);
        fields.append(saveRow);
        if (row.manual) {
          const undo = create('button', 'text', '恢复识别');
          undo.onclick = () => updateRow(true);
          fields.append(undo);
        }
        editor.append(fields);
        const pickButton = create('button', 'text cutPick', '选此段');
        pickButton.dataset.cut = item.id + '/' + row.index;
        pickButton.hidden = !item.usage;
        pickButton.onclick = () => {
          if (analyzingId === item.id) {
            note.textContent = '本条视频正在重新分段，请稍后再选。';
            return;
          }
          const id = pickButton.dataset.cut;
          if (cuts.has(id)) {
            cuts.delete(id);
          } else {
            const duration = [...cuts.values()].reduce((sum, { pick }) => sum + pick.end - pick.start, 0);
            if (cuts.size >= 24 || duration + row.end - row.start > 120.001) {
              note.textContent = '每次最多选 24 段，合计不超过 120 秒。';
              return;
            }
            const pick = { key: item.id, revision: item.revision, index: row.index, start: row.start, end: row.end };
            cuts.set(id, { pick, name: item.name, label: row.actions[0] || row.objects[0] || '待确认' });
          }
          updateCuts();
        };
        box.append(jump, pickButton, editor);
        results.append(box);
      }
      applyFilter();
      column.append(panel);
    }
    column.append(links, settings);
    inspector.append(column);
    updateCuts();
  }
  function cardFor(item) {
    const card = create('div', 'mediaCard');
    card.dataset.key = item.id;
    const open = create('button', 'mediaOpen');
    open.title = item.name + ' · ' + item.id.slice(0, 8);
    open.setAttribute('aria-label', '预览 ' + item.name);
    const figure = create('span', 'mediaImage');
    const hits = mode.value === 'scene' && (find.value.trim() || action || evidence.value) ?
      item.segments.filter(row => sceneMatch(row)) : [];
    const label = create('span', 'mediaBadge');
    label.append(icon(item.video ? 'player-play' : 'photo'));
    if (hits.length) {
      label.append(hits.length + ' 段 · ' + hits[0].start + 's');
    } else if (item.seconds) {
      const seconds = Math.round(item.seconds);
      label.append(Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0'));
    }
    if (!archived) {
      const thumb = hits.length ? create('img', 'thumb') : thumbnail(libraryAsset(item));
      thumb.alt = '';
      thumb.loading = 'lazy';
      thumb.onerror = () => thumb.replaceWith(create('small', '', '暂无预览'));
      if (hits.length) {
        const index = item.segments.indexOf(hits[0]);
        thumb.src = '/library/' + item.id + '/segments/' + index + '/thumb?revision=' + item.revision;
      }
      figure.append(thumb);
    } else {
      figure.append(icon('trash'));
    }
    figure.append(label);
    const meta = create('span', 'mediaCaption');
    const stateLabel = libraryIntake.pending(item) ? '整理中' : item.indexState === 'failed' ? '识别失败' : productLabels(item).join(' · ');
    const statusText = hits.length ? sceneSource(hits[0]) + ' · ' : '';
    meta.append(create('span', '', statusText + (stateLabel || '其他素材')));
    const used = libraryIntake.used(references?.[item.id] || []);
    if (used) {
      meta.append(create('small', '', used + ' 条引用'));
    }
    open.append(figure, create('strong', '', item.name), meta);
    open.onclick = () => {
      previewItem(item);
      if (matchMedia('(max-width:780px)').matches) {
        inspector.scrollIntoView({ block: 'start' });
      }
    };
    const box = create('input');
    box.type = 'checkbox';
    box.hidden = archived;
    box.checked = checked.has(item.id);
    box.setAttribute('aria-label', '选择 ' + item.name);
    box.onchange = () => {
      if (box.checked && checked.size >= 24) {
        box.checked = false;
        notify('一次最多选择 24 份素材。');
        return;
      }
      if (box.checked) {
        checked.add(item.id);
      } else {
        checked.delete(item.id);
      }
      updateSelection();
    };
    card.append(open, box);
    return card;
  }
  const draw = () => {
    libraryIntake.updateStatus(status, items, references);
    paintAnalysis();
    const options = [
      ['', '全部状态'], ['uploaded', '本机上传'], ['used', '成片已引用'],
      ['unused', '暂无引用'], ['pending', '整理中'], ['failed', '识别失败'],
      ...(state.sample?.localEditorial ? [['analyzed', '已分析原声与文字'], ['waiting', '待分析原声与文字']] : []),
      ...(state.sample?.smartLibrary ? [
        ...(state.sample?.admissionLevels ? ['可优先选用', '仅供试剪', '需要复核', '暂不可用'].map(level => {
          const count = items.filter(row => !row.archived && row.admission?.level === level).length;
          return ['grade-' + level, `准入 · ${level}（${count}）`];
        }) : []),
        ...['竖屏候选', '更适合3:4', '需补高清', '待复核'].map(stage => {
          const count = items.filter(row => !row.archived && row.usage &&
            row.suitability?.intake?.stage === stage).length;
          return [stage, `入库 · ${stage}（${count}）`];
        }),
        ['proofAvailable', '有卖点线索'],
        ['proofReview', '原片表述需核实'],
        ['smartReady', '竖屏单点初筛（' + items.filter(i => !i.archived && i.suitability?.state === '优先查看').length + '）'],
        ['smartZoom', '竖屏放大预警'],
        ['smartCheck', '选材需复核'],
        ['smartUsed', '已登记送审'],
      ] : []),
      ...(state.sample?.subtitleProduct ? [
        ['caption', '字幕含品名'], ['captionApplied', '字幕已补标'], ['captionCheck', '字幕品名待核对'],
        ['captionConflict', '字幕与标签有分歧（' + items.filter(item => canAnalyze(item) && subtitleConflict(item)).length + '）'],
        ['untagged', '缺少商品标签（' + items.filter(item => canAnalyze(item) && !item.productTags?.length).length + '）'],
      ] : []),
      ['reviewMissing', '核验后仍缺商品'], ['astraDone', 'Astra 高把握'],
      ['astraCheck', 'Astra 待确认'], ['astraErr', '核验异常或跳过'],
    ];
    if (recent.size) {
      options.splice(1, 0, ['recent', '本次上传']);
    }
    const selectedScope = scope.value;
    scope.replaceChildren(...options.map(([key, title]) => new Option(title, key)));
    scope.value = selectedScope;
    scope.hidden = archived;
    const all = items.filter(item => {
      if (item.archived !== archived) {
        return false;
      }
      if (archived || !scope.value) {
        return true;
      }
      if (['analyzed', 'waiting', 'caption', 'captionCheck', 'captionApplied', 'captionConflict', 'untagged'].includes(scope.value) &&
          !canAnalyze(item)) {
        return false;
      }
      const count = references && libraryIntake.used(references[item.id] || []);
      const intake = item.usage && item.suitability?.intake;
      if (scope.value.startsWith('grade-')) {
        return item.admission?.level === scope.value.slice(6);
      }
      if (intake?.stage === scope.value) {
        return true;
      }
      return {
        proofAvailable: Boolean(intake?.proof?.view),
        proofReview: intake?.proof?.sensitive?.length > 0,
        uploaded: !item.linked, used: count > 0, unused: count === 0, recent: recent.has(item.id),
        pending: libraryIntake.pending(item), failed: item.indexState === 'failed',
        analyzed: item.editorial?.complete, waiting: item.video && item.usage &&
          item.indexState === 'ready' && !item.editorial?.complete,
        caption: Boolean(item.subtitleProduct),
        smartReady: item.suitability?.state === '优先查看',
        smartZoom: item.suitability?.state === '放大预警',
        smartCheck: ['需复核', '尺寸待核实'].includes(item.suitability?.state) || item.suitability?.risk > 0,
        smartUsed: item.suitability?.registered,
        captionApplied: item.subtitleProduct?.state === 'applied',
        captionCheck: needsSubtitleCheck(item),
        captionConflict: subtitleConflict(item),
        untagged: !item.productTags?.length,
        reviewMissing: needsProductReview(item),
        astraDone: item.astra?.state === 'recognized', astraCheck: item.astra?.state === 'uncertain',
        astraErr: ['invalid', 'unknown', 'skipped', 'changed'].includes(item.astra?.state),
      }[scope.value];
    });
    const folder = item => {
      if (libraryIntake.pending(item)) {
        return '整理中';
      }
      return item.group && item.group !== '待确认' ? item.group : '其他素材';
    };
    if (group && !all.some(row => folder(row) === group)) {
      group = '';
      category = '';
      action = '';
    }
    const groupItems = all.filter(item => !group || folder(item) === group);
    const types = [...new Set(groupItems.flatMap(productLabels))].sort();
    const actionNames = item => mode.value === 'scene' ? (item.segments || []).flatMap(row => row.actions) : [
      ...(item.actions || []), ...(item.segments || []).filter(row => row.astra).flatMap(row => row.actions),
      ...(item.commonRanges || []).map(cue => '通用 · ' + cue.action),
    ];
    const actions = [...new Set(groupItems.flatMap(actionNames))].sort();
    const resetPage = () => {
      shown = 36;
      list.scrollTop = 0;
      draw();
    };
    tree.replaceChildren();
    const folders = [...new Set(all.map(folder))].sort();
    for (const key of ['', ...folders]) {
      const count = key ? all.filter(item => folder(item) === key).length : all.length;
      const node = create('button', '', key || '全部素材');
      node.append(create('small', '', count));
      node.setAttribute('aria-pressed', String(group === key));
      node.onclick = () => {
        group = key;
        category = '';
        action = '';
        matches = null;
        find.value = '';
        resetPage();
      };
      tree.append(node);
    }
    const filter = (title, values, value, update) => {
      const field = create('select');
      field.setAttribute('aria-label', title);
      field.add(new Option(title, ''));
      values.forEach(label => field.add(new Option(label, label)));
      field.value = value;
      field.onchange = () => {
        update(field.value);
        resetPage();
      };
      return field;
    };
    filters.replaceChildren(scope, filter('全部商品标签', types, category, value => { category = value; }),
      filter('全部动作', actions, action, value => { action = value; }));
    if (mode.value === 'scene') {
      filters.append(evidence);
      evidence.onchange = resetPage;
    }
    const term = find.value.trim().toLowerCase();
    const allowed = new Set(groupItems.map(row => row.id));
    const entries = (matches || groupItems).filter(item => allowed.has(item.id) &&
      (!group || folder(item) === group) && (!category || productLabels(item).includes(category)) &&
      (!action || actionNames(item).includes(action)) && (mode.value === 'scene' ? item.segments?.some(row => sceneMatch(row)) : matches ||
        [item.name, item.tags, item.visual, item.subtitleProduct?.name, item.editorial?.speech, item.editorial?.words,
          item.suitability?.intake?.proof?.view, item.suitability?.intake?.proof?.form,
          ...productLabels(item), ...actionNames(item)].join(' ').toLowerCase().includes(term)));
    if (!matches) {
      const verified = item => mode.value === 'scene' && term &&
        item.segments?.some(row => (row.checked || row.manual) && sceneMatch(row));
      entries.sort((left, right) => Number(Boolean(verified(right))) - Number(Boolean(verified(left))) ||
        Number(recent.has(right.id)) - Number(recent.has(left.id)) ||
        Number(Boolean(left.linked)) - Number(Boolean(right.linked)) || (right.addedAt || 0) - (left.addedAt || 0));
    }
    list.replaceChildren();
    const help = state.sample?.localEditorial ? '可搜标签、已分析的口播和画面文字，按回车查相似画面' :
      '上传后自动打商品标签，按回车查相似画面';
    note.textContent = entries.length + ' 条视频 · ' + (mode.value === 'scene' ? '同段匹配全部词，搜“锅”也含炒锅等 · 已复核片段优先' : matches && !archived ?
      '按画面相关度排序' : help);
    if (!entries.length) {
      list.append(create('p', 'muted', '当前范围没有匹配素材。'));
    }
    archive.textContent = archived ? '返回全部素材' : '已移出';
    const shownItems = entries.slice(0, shown);
    list.append(...shownItems.map(cardFor));
    updateSelection();
    updateCuts();
    if (visible()) {
      previewItem(shownItems.find(item => item.id === focusId) || shownItems[0]);
    }
    if (shown < entries.length) {
      const more = create('button', 'text', '继续查看 · 还有 ' + (entries.length - shown) + ' 项');
      more.onclick = () => {
        const position = list.scrollTop;
        shown += 36;
        draw();
        list.scrollTop = position;
      };
      list.append(more);
    }
  };
  const analysisBar = $('analysisBar');
  const analysisToggle = $('analysisToggle');
  let analysisTimer;
  let analysisVersion = 0;
  let cursor = 0;
  let scan;
  let controlling = false;
  let pendingAnalysisDraw = false;
  const subtitleConflict = item => item.subtitleProduct?.reviewMismatch || item.subtitleProduct?.state === 'conflict';
  const needsSubtitleCheck = item => subtitleConflict(item) || item.subtitleProduct?.state === 'candidate';
  const canAnalyze = item => !item.archived && item.video && item.usage && item.indexState === 'ready';
  const paintAnalysis = () => {
    if (!scan) {
      return;
    }
    const eligible = items.filter(canAnalyze);
    const done = eligible.filter(item => item.editorial?.complete).length;
    const left = eligible.length - done;
    const pending = eligible.filter(needsSubtitleCheck).length;
    const names = eligible.filter(item => item.subtitleProduct).length;
    const phase = !scan.active && !left ? '已完成' : scan.phase === '空闲' ? '待分析' : scan.phase;
    $('analysisMeter').max = eligible.length || 1;
    $('analysisMeter').value = done;
    $('analysisCount').textContent = phase + '　' + done + ' / ' + eligible.length;
    $('analysisLeft').textContent = '待分析 ' + left;
    $('analysisNames').textContent = '字幕含品名 ' + names;
    const applied = eligible.filter(item => item.subtitleProduct?.state === 'applied').length;
    $('analysisApplied').textContent = '字幕已补标 ' + applied;
    $('analysisCheck').textContent = '待核对 ' + pending;
    const seconds = scan.seconds && left ? Math.ceil(scan.seconds * left / 60) : 0;
    const eta = seconds && phase === '正在分析' ? '约剩 ' + seconds + ' 分钟' : '';
    const issue = scan.failed ? scan.failed + ' 条失败' : '';
    $('analysisNow').textContent = [scan.current, eta, issue].filter(Boolean).join(' · ');
    analysisToggle.hidden = !scan.active && !left;
    analysisToggle.disabled = controlling || running;
    analysisToggle.dataset.action = scan.active ? (scan.paused ? 'resume' : 'pause') : 'start';
    analysisToggle.textContent = scan.active ? (scan.paused ? '继续分析' : '暂停分析') :
      (scan.failed || phase === '已中断' ? '继续未完成项' : '分析剩余素材');
    analysisBar.hidden = archived || !eligible.length;
  };
  async function updateAnalysis(action) {
    if (!visible() || !state.sample?.analysisBoard || controlling) {
      return;
    }
    clearTimeout(analysisTimer);
    analysisVersion += 1;
    const version = analysisVersion;
    try {
      if (action) {
        controlling = true;
        analysisToggle.disabled = true;
        await request('/library/analysis/control', JSON.stringify({ action }));
      }
      const result = await request('/library/analysis/status?after=' + cursor);
      if (version !== analysisVersion || !visible()) {
        return;
      }
      scan = result;
      if (!running) {
        const updates = new Map(result.changes.map(row => [row.id, row]));
        items.forEach(item => {
          const update = updates.get(item.id);
          if (update && !item.archived && item.usage && item.revision === update.revision &&
              (!item.editorial?.complete || !update.editorial.complete)) {
            Object.assign(item, update);
            pendingAnalysisDraw = true;
          }
        });
        cursor = result.cursor;
        if (pendingAnalysisDraw && !inspector.contains(document.activeElement) && !analyzingId && previewClip.paused) {
          pendingAnalysisDraw = false;
          const position = list.scrollTop;
          draw();
          list.scrollTop = position;
        }
      }
      $('analysisError').hidden = true;
      paintAnalysis();
    } catch (error) {
      if (version === analysisVersion && visible()) {
        analysisBar.hidden = false;
        $('analysisError').hidden = false;
        $('analysisError').textContent = error instanceof TypeError ? '连接中断，正在重新核对进度' : error.message;
        $('analysisCount').textContent = '进度待更新';
        $('analysisNow').textContent = '';
        analysisToggle.hidden = true;
      }
    } finally {
      if (action) {
        controlling = false;
      }
      if (version === analysisVersion && visible()) {
        analysisToggle.disabled = running;
        analysisTimer = setTimeout(updateAnalysis, running ? 2000 : 8000);
      } else if (action && visible()) {
        updateAnalysis();
      }
    }
  }
  analysisToggle.onclick = () => updateAnalysis(analysisToggle.dataset.action);
  for (const [id, value] of [['analysisCount', 'analyzed'], ['analysisLeft', 'waiting'],
    ['analysisNames', 'caption'], ['analysisApplied', 'captionApplied'], ['analysisCheck', 'captionCheck']]) {
    $(id).onclick = () => {
      if (!running) {
        scope.value = scope.value === value ? '' : value;
        scope.onchange();
      }
    };
  }
  const resetFilters = () => {
    group = '';
    evidence.value = '';
    action = '';
    category = '';
    matches = null;
    shown = 36;
    find.value = '';
    list.scrollTop = 0;
  };
  scope.onchange = () => {
    resetFilters();
    draw();
  };
  add.onclick = () => upload.click();
  upload.onchange = () => task(async () => {
    const files = Array.from(upload.files);
    upload.value = '';
    if (!files.length) {
      return;
    }
    recent = await libraryIntake.upload(files, report);
    [items, references] = await Promise.all([
      request('/library'), request('/library/references').catch(() => null),
    ]);
    archived = false;
    studio.picked = false;
    resetFilters();
    scope.replaceChildren(new Option('全部状态', ''));
    if (recent.size) {
      scope.add(new Option('本次上传', 'recent'));
      scope.value = 'recent';
    }
    focusId = '';
    draw();
  });
  archive.onclick = () => {
    archived = !archived;
    scope.value = '';
    resetFilters();
    draw();
  };
  find.oninput = () => {
    matches = null;
    shown = 36;
    list.scrollTop = 0;
    draw();
  };
  mode.onchange = () => {
    evidence.value = '';
    find.placeholder = mode.value === 'scene' ? '同段标签，例 鸡蛋 碗 锅' : '搜索商品标签、文件或动作';
    find.setAttribute('aria-label', find.placeholder);
    group = '';
    category = '';
    action = '';
    find.oninput();
    find.focus();
  };
  find.onkeydown = event => {
    const goal = find.value.trim();
    if (mode.value === 'scene' || event.key !== 'Enter' || event.isComposing || !goal || archived || goal.startsWith('通用')) {
      return;
    }
    event.preventDefault();
    task(async () => {
      note.textContent = '正在本机搜索视频内容…';
      const found = await request('/library/select', JSON.stringify({ goal, limit: 24 }));
      if (goal !== find.value.trim() || archived) {
        return;
      }
      list.scrollTop = 0;
      const byId = new Map(items.map(item => [item.id, item]));
      matches = found.map(item => byId.get(item.id)).filter(Boolean);
      draw();
    });
  };
  select.onclick = () => {
    try {
      const chosen = Array.from(checked, id => items.find(a => a.id === id));
      if (!chosen.length || chosen.length > 24) {
        throw new Error('请选择 1 到 24 份素材');
      }
      if (chosen.some(item => !item || item.archived) ||
          chosen.reduce((sum, item) => sum + item.bytes, 0) > 1024 ** 3) {
        throw new Error('选中素材已移出或超过 1 GB，请重新选择。');
      }
      useLibrary(false);
      clearReference();
      useItems(chosen);
      checked.clear();
      workspace.home();
    } catch (error) {
      note.textContent = error.message;
    }
  };
  function refresh() {
    updateAstra();
    clearTimeout(analysisTimer);
    analysisVersion += 1;
    task(async () => {
      note.textContent = '读取素材库…';
      const [catalog, links] = await Promise.all([
        request('/library'), request('/library/references').catch(() => null),
      ]);
      items = catalog;
      references = links;
      const active = new Map(items.filter(item => !item.archived).map(item => [item.id, item]));
      checked.forEach(id => {
        if (!active.has(id)) {
          checked.delete(id);
        }
      });
      if (matches) {
        matches = matches.map(item => active.get(item.id)).filter(Boolean);
      }
      draw();
      list.scrollTop = savedTop;
      if (visible()) {
        analysisTimer = setTimeout(updateAnalysis, 0);
      }
    });
  }
  $('libraryRefresh').onclick = () => {
    savedTop = list.scrollTop;
    refresh();
  };
  function show() {
    $('player').pause();
    // Stores use the one resumable entry in 导入与复核. Keep local intake for an empty catalog.
    const turn = ++importRevision;
    add.hidden = true;
    request('/materials/status').then(info => {
      if (turn === importRevision && visible()) {
        add.hidden = !info.canImport || info.shops.length > 0 || Boolean(state.sample?.filmPreview);
      }
    }).catch(() => {
      if (turn === importRevision && visible()) {
        notify('暂时无法确认可用的导入方式，请在导入与复核中重试。');
      }
    });
    document.body.classList.add('inLibrary');
    page.hidden = false;
    $('desk').removeAttribute('aria-current');
    $('shelf').setAttribute('aria-current', 'page');
    document.title = '素材库 · 剪序';
    if (!running) {
      refresh();
    } else if (focusId) {
      previewItem(items.find(item => item.id === focusId));
    }
  }
  function hide() {
    if (!visible()) {
      return;
    }
    savedTop = list.scrollTop;
    clearTimeout(astraTimer);
    astraSequence += 1;
    clearTimeout(analysisTimer);
    analysisVersion += 1;
    watcher.stop();
    displayedItem = undefined;
    stopPreview();
    page.hidden = true;
    document.body.classList.remove('inLibrary');
    $('shelf').removeAttribute('aria-current');
  }
  return { visible, show, hide };
}
