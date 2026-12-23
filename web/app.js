'use strict';

const $ = id => document.getElementById(id);
const state = { assets: [], shots: [], dirty: true, demo: true, sample: null };
const sounds = { music: null, voice: null };
const switches = ['voice', 'music', 'subtitles'];
const fields = ['ratio', 'seconds', 'fit', 'timing'];
const showcase = () => $('timing').value === 'showcase';
const create = (tag, className = '', text = '') => {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
};
const icon = (name, el = create('i')) => {
  el.style.setProperty('--icon', 'url(/web/icons/' + name + '.svg)');
  el.setAttribute('aria-hidden', 'true');
  return el;
};
const button = (name, title, action) => {
  const el = create('button', 'text');
  el.title = title;
  el.setAttribute('aria-label', title);
  el.append(icon(name));
  el.onclick = action;
  return el;
};
let noticeTimer;
function notify(text) {
  clearTimeout(noticeTimer);
  $('notice').textContent = text;
  $('notice').hidden = false;
  noticeTimer = setTimeout(() => { $('notice').hidden = true; }, 5500);
}
function lock(active) {
  document.body.classList.toggle('busy', active);
  document.querySelector('main').inert = active || !$('workflow').hidden;
  $('moreTools').disabled = active;
  $('shelf').disabled = active;
  if (!active) {
    $('studioStatus').hidden = true;
  }
  $('prompt').readOnly = active;
  $('plan').disabled = active;
  $('inspectPlan').disabled = active;
  $('flowAction').disabled = active;
  $('guide').disabled = active;
  $('render').disabled = active;
  $('history').disabled = active;
}
async function request(url, body, workflowId) {
  const headers = { 'X-Local-Edit': '1' };
  if (workflowId) {
    headers['X-Workflow-Id'] = workflowId;
  }
  const opts = body ? { method: 'POST', headers, body } : {};
  if (typeof body === 'string') {
    headers['Content-Type'] = 'application/json';
  }
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) {
    const message = typeof data.detail === 'string' ? data.detail : '请检查素材、提示词和成片设置';
    const err = new Error(message);
    err.status = res.status;
    throw err;
  }
  return data;
}
function handle(err) {
  notify(err instanceof TypeError ? '无法连接，请检查本机剪辑服务' : err.message);
}
function preview(src, label = '') {
  workspace.previewChanged(src);
  const player = $('player');
  player.dataset.sample = String(src === '/web/bean-rank-sale.mp4');
  player.pause();
  if (src === '/story') {
    player.poster = '/web/star-cover.jpg';
  } else {
    player.removeAttribute('poster');
  }
  player.hidden = !src;
  $('loading').hidden = true;
  $('empty').hidden = Boolean(src);
  $('previewLabel').textContent = label;
  $('download').hidden = !src;
  $('format').textContent = '';
  if (src) {
    player.src = src;
    $('download').download = src.startsWith('/output/') ? '待复核-' + src.split('/').at(-1) : '';
    $('download').href = src;
    player.onloadedmetadata = () => {
      const { videoWidth, videoHeight, duration } = player;
      $('format').textContent = videoWidth + ' × ' + videoHeight + '  ·  ' +
        Math.round(duration) + ' 秒';
    };
  } else {
    player.removeAttribute('src');
    player.load();
  }
}
function modified() {
  state.retryFootage = false;
  $('selling').hidden = true;
  if (!$('player').hidden && !$('previewPick').value && $('player').dataset.sample !== 'true') {
    $('previewLabel').textContent = '旧版预览 · 修改后请重新剪辑';
  }
}
function thumbnail(asset, anchor = null) {
  const hasFrame = asset.video && anchor !== null;
  const element = create(hasFrame || (asset.video && !asset.poster) ? 'video' : 'img', 'thumb');
  element.src = hasFrame ? asset.url + '#t=' + anchor : (asset.poster || asset.url);
  element.title = asset.name;
  if (element.tagName === 'VIDEO') {
    element.muted = true;
    element.preload = 'metadata';
    element.playsInline = true;
  } else {
    element.alt = asset.name;
  }
  return element;
}
function refreshTime() {
  const count = state.shots.length;
  if (count && !$('selling').hidden && state.shots.every(shot => shot.pace)) {
    const totalPace = state.shots.reduce((sum, shot) => sum + shot.pace, 0);
    let tick = 0;
    const cuts = state.shots.map(shot => {
      tick += shot.pace;
      return tick * Number($('seconds').value) / totalPace;
    });
    showShotTimes([0, ...cuts]);
    return;
  }
  const duration = Math.max(count, Number($('seconds').value));
  const times = [0];
  const extra = state.shots.map(shot => (shot.duration || 1) - 1);
  const total = extra.reduce((sum, value) => sum + value, 0);
  let elapsed = 0;
  for (let j = 1; j <= count; j += 1) {
    if (showcase()) {
      const [, low, high] = state.sample.showcase[j - 1];
      times.push(times[j - 1] + ((low + high) / 2));
    } else {
      const scale = $('timing').value === 'beat' ? (sounds.music?.bpm || 120) / 60 : 24;
      elapsed += extra[j - 1];
      const ideal = total ? j + ((duration - count) * elapsed / total) : j * duration / count;
      const snap = Math.round(ideal * scale) / scale;
      const limit = Math.min(Math.round(snap * 24) / 24, duration - count + j);
      times.push(j === count ? duration : Math.max(times[j - 1] + 1, limit));
    }
  }
  showShotTimes(times);
}
function showShotTimes(times) {
  const format = t => String(Number(t.toFixed(2))).padStart(2, '0');
  document.querySelectorAll('.shot small').forEach((el, i) => {
    el.textContent = format(times[i]) + ' – ' + format(times[i + 1]) + ' s';
  });
}
function changeList() {
  releaseVoice();
  modified();
  $('notes').textContent = '已手动调整，请核对各镜头的素材和文案。';
  drawShots();
}
function move(index, offset) {
  const [shot] = state.shots.splice(index, 1);
  state.shots.splice(index + offset, 0, shot);
  changeList();
}
function shotOptions(shot, index) {
  const options = create('div', 'cutOptions');
  const add = (key, label, choices) => {
    const field = create('select');
    field.setAttribute('aria-label', `第 ${index + 1} 镜${label}`);
    choices.forEach(([value, name]) => field.add(new Option(name, value)));
    field.value = shot[key] || choices[0][0];
    field.onchange = () => {
      state.shots[index][key] = key === 'overlap' ? Number(field.value) : field.value;
      if (key === 'transition') {
        options.replaceWith(shotOptions(state.shots[index], index));
      }
      modified();
    };
    options.append(field);
  };
  if (index) {
    add('transition', '入镜', transitionChoices);
    if (shot.transition && shot.transition !== 'cut') {
      add('overlap', '转场帧数', Array.from({ length: 13 }, (_, i) => [i + 3, `${i + 3} 帧`]));
    }
  }
  add('effect', '画面特效', effectChoices);
  if (shot.scene_prompt || shot.generated || !state.assets[shot.source].video) {
    add('motion', '取景', [['hold', '静止'], ['push', '缓推'], ['pull', '缓拉']]);
  }
  return options;
}
function shotRow(shot, index) {
  const el = create('div', 'shot');
  const bar = create('div', 'row');
  const up = button('arrow-up', '上移', () => move(index, -1));
  const down = button('arrow-down', '下移', () => move(index, 1));
  const remove = button('trash', '移除镜头', () => {
    state.shots.splice(index, 1);
    changeList();
  });
  up.disabled = index === 0;
  down.disabled = index === state.shots.length - 1;
  remove.disabled = state.shots.length === 1 || showcase();
  bar.append(create('b', '', String(index + 1).padStart(2, '0')), create('small'),
    create('div', 'spacer'), up, down, remove);
  const body = create('div', 'shotbody');
  const column = create('div');
  const select = create('select');
  select.setAttribute('aria-label', '镜头 ' + (index + 1) + ' 素材');
  state.assets.forEach((asset, i) => select.add(new Option(asset.name, i)));
  select.value = shot.source;
  if (shot.scene_prompt || shot.generated) {
    select.add(new Option(shot.generated ? 'AI 生成图' : '等待生成场景', 'art'));
    select.value = 'art';
  }
  select.onchange = () => {
    const crop = closeups.get(shot);
    if (crop) {
      URL.revokeObjectURL(crop.url);
      closeups.delete(shot);
    }
    state.shots[index].generated = null;
    state.shots[index].scene_prompt = '';
    state.shots[index].source = Number(select.value);
    state.shots[index].poster = false;
    state.shots[index].framing = null;
    state.shots[index].model_clip = false;
    state.shots[index].anchor = null;
    if (!shot.purpose) {
      state.shots[index].query = '';
    }
    el.replaceWith(shotRow(state.shots[index], index));
    refreshTime();
    modified();
  };
  const caption = create('textarea');
  caption.setAttribute('aria-label', '镜头 ' + (index + 1) + ' 文案');
  caption.placeholder = '添加字幕或配音文案';
  caption.maxLength = 36;
  caption.value = shot.text;
  caption.oninput = () => {
    releaseVoice();
    state.shots[index].text = caption.value.replace(/\s+/g, ' ');
    modified();
  };
  column.append(select, caption);
  body.append(shotThumbnail(shot), column);
  el.append(bar);
  if (showcase()) {
    el.append(create('div', 'shotHint', state.sample.showcase[index][0]));
  }
  if (shot.poster && !shot.generated) {
    el.append(create('div', 'shotHint', '海报保留原字 · 不叠字幕'));
  }
  if (shot.model_clip && !shot.generated) {
    el.append(create('div', 'shotHint', '已指定模特视频'));
  }
  if (shot.purpose) {
    el.append(create('div', 'shotHint', shot.purpose));
  }
  if (shot.query && !shot.scene_prompt && !shot.generated) {
    const medium = state.assets[shot.source].video ? '视频' : '图片';
    const moment = typeof shot.anchor === 'number' ? '取样 ' + shot.anchor.toFixed(2) + ' 秒' : medium;
    el.append(create('div', 'matchHint', shot.query + ' · ' + moment));
  }
  el.append(body, shotOptions(shot, index));
  if (closeups.has(shot) && !shot.generated) {
    el.append(cropSwitch(shot, index));
  }
  appendArtControls(el, shot, index);
  return el;
}
function drawShots() {
  $('shots').replaceChildren(...state.shots.map(shotRow));
  $('shotCount').textContent = state.shots.length;
  $('append').disabled = !state.shots.length || state.dirty || showcase();
  refreshTime();
}
function standardCut() {
  return !state.demo && !document.body.classList.contains('advanced') && !studio.customized &&
    studio.placement === 'feed' && !sounds.voice && $('artMode').value === 'off';
}
function trialSelection() {
  return (!studio.auto || studio.picked) && state.assets.find(asset => asset.previewOnly);
}
function cutOptions() {
  const active = standardCut();
  $('autoControls').hidden = !active;
  $('confirmLine').hidden = !active || studio.auto || Boolean(trialSelection()) ||
    !state.assets.length || state.assets.every(asset => asset.usage);
  if (!active) {
    return;
  }
  const local = $('cutMode').value === 'local';
  const multiple = Number($('batchSize').value) > 1;
  const scoped = studio.auto && Boolean($('scope').value.trim());
  $('sharedLine').hidden = !(local || multiple) || scoped;
  if (multiple) {
    $('cutHint').textContent = scoped ? '按指定范围混剪，不补其他通用镜头。' :
      '本机混剪，优先换开头和取材时段。通用镜头仅作示意，缺少差异时少出片。';
  } else if (trialSelection()) {
    $('cutHint').textContent = '缺少已授权同款，改用本机试剪。可选多个混剪版本。';
  } else {
    $('cutHint').textContent = local ? '本机核对原声、贴字和动作。线索冲突时排除原片，证据不足仅供预览。' :
      '选择 2–5 条自动切换为本机混剪，使用不同的开头和镜头组合。';
  }
}
function planMode() {
  cutOptions();
  const auto = $('autoPlan').checked;
  $('goalLabel').textContent = studio.auto ? '商品信息与剪辑要求' : auto ? '想拍什么？' : '剪辑目标';
  $('plan').replaceChildren(icon('wand'), auto ? 'AI 规划' : '生成分镜');
  const shared = $('shareCopy').checked ? '目标、场景标签和海报文字' : '目标和场景标签';
  const imageMode = $('artMode').value;
  const details = imageMode === 'product' ? '会上传所选参考画面并按张生图。' :
    (imageMode === 'atmosphere' ? '会按张生成环境图。' : '原素材留在本机。');
  $('aiNote').textContent = auto ?
    'AI 分析与编导会发送' + shared + '，可能分次计费。' + details :
    '手动模式仅在本机解析画面顺序与引号内的台词。';
  if (standardCut() && $('cutMode').value === 'local') {
    $('aiNote').textContent = '仅在本机分析。可写商品名、时长，或用双引号指定每句字幕。';
  }
  if (standardCut() && trialSelection()) {
    $('aiNote').textContent = '本次仅在本机选镜和编排。核实货号和使用权后，可在素材库登记并重新生成。';
  }
  $('prompt').placeholder = auto || standardCut() ? '例如，商品名称：焦糖爆米花，15 秒，先展示爆开的瞬间，再展示成品。' :
    '例如，画面：外观、提手。用双引号分隔每句文案。';
}
function invalidate() {
  workflowPanel.detach();
  $('selling').hidden = true;
  removeCrops();
  state.dirty = true;
  $('treatment').hidden = true;
  $('polished').value = '';
  planMode();
  updateArtMode();
  state.shots = [];
  drawShots();
  $('notes').textContent = $('autoPlan').checked ?
    '写下目标，AI 会润色提示词、规划每个镜头并撰写台词。也可以直接一键生成视频。' :
    '生成分镜后可调整顺序和文案，也可以直接一键生成视频。';
  $('chars').textContent = $('prompt').value.length + ' / 1200';
  modified();
}
function drawAssets() {
  const picked = state.assets.filter(a => !a.companion);
  if (!state.lastPicked || state.lastPicked.length !== picked.length ||
      picked.some((item, i) => state.lastPicked[i] !== item)) {
    $('confirmInputs').checked = false;
    state.lastPicked = picked;
  }
  cutOptions();
  refreshCasting();
  $('count').textContent = state.assets.length ? state.assets.length + ' 份' : '';
  $('assets').replaceChildren(...state.assets.map((item, i) => {
    const el = create('figure', 'asset');
    el.append(thumbnail(item), icon(item.video ? 'video' : 'photo'));
    if (!state.demo) {
      el.append(button('x', '移除 ' + item.name, () => {
        if (item.companion) {
          state.suppressedCompanion = true;
        }
        useLibrary(false);
        clearReference();
        URL.revokeObjectURL(item.url);
        state.assets.splice(i, 1);
        if (!item.companion) {
          state.assets = state.assets.filter(asset => !asset.companion);
        }
        drawAssets();
        invalidate();
      }));
    }
    return el;
  }));
  $('drop').hidden = studio.auto && !studio.picked;
  $('draftOriginals').hidden = $('drop').hidden || !state.assets.length;
  $('viewDraft').textContent = '原素材记录 · ' + state.assets.length + ' 份';
  $('viewDraft').onclick = () => originalLog.draft(state.assets, studio.auto);
  $('keepLine').hidden = !state.assets.some(asset => asset.file);
  if ($('drop').hidden) {
    $('count').textContent = '';
  }
  let tip = state.assets.length ? '可以继续添加同款商品的图片和视频。' :
    '可上传图片、视频，或从素材库选择。不选素材时可按商品匹配。';
  if (state.demo) {
    tip = '示例素材 · 导入自己的文件将替换示例';
  } else if (state.assets.length && state.assets.every(asset => !asset.video)) {
    tip = '默认只补已授权同款实拍。没有可用视频时保留图文预览。';
  }
  if (studio.auto) {
    tip = studio.picked ? '已从本机素材库选取，请核对商品款式。' :
      standardCut() ? '填写商品名称和要求。可使用运营授权素材，填写货号会限定同款。' :
        '生成时按目标从素材库选取。';
  }
  const trial = trialSelection();
  if (trial) {
    tip = '本机试剪 · ' + trial.previewCategory + ' · ' + state.assets.length + ' 条视频，未核实同款与授权。';
  }
  $('mediaNote').textContent = tip;
}
function addFiles(files) {
  const list = Array.from(files);
  if (!list.length) {
    return;
  }
  const existing = state.demo ? [] : state.assets.filter(item => !item.companion);
  const size = existing.reduce((sum, item) => sum + (item.file?.size ?? item.bytes), 0);
  if (existing.length + list.length > 24 ||
      size + list.reduce((sum, f) => sum + f.size, 0) > 1024 ** 3) {
    notify('一次最多 24 份素材，合计不超过 1 GB');
    return;
  }
  if (list.some(f => !f.size || !/\.(jpg|jpeg|png|webp|mp4|m4v|mov|webm)$/i.test(f.name))) {
    notify('包含空文件或不支持的格式，请检查素材。');
    return;
  }
  if (state.demo && $('prompt').value === state.initialGoal) {
    $('prompt').value = '';
    $('autoPlan').checked = state.sample.ai;
    $('visual').checked = true;
  }
  if (state.demo === 'story') {
    clearSounds();
    $('visual').checked = true;
    if ($('seconds').value === '36') {
      $('seconds').value = '15';
    }
  }
  useLibrary(false);
  if (state.demo) {
    clearReference();
    startGuanghe();
  }
  state.demo = false;
  state.suppressedCompanion = false;
  state.assets = existing.concat(list.map(file => ({
    file, name: file.name, video: /\.(mp4|mov|webm|m4v)$/i.test(file.name),
    url: URL.createObjectURL(file),
  })));
  preview(null);
  drawAssets();
  invalidate();
}
function settings() {
  const config = { placement: studio.placement };
  fields.forEach(key => { config[key] = $(key).value; });
  switches.forEach(key => { config[key] = $(key).checked; });
  config.seconds = Number(config.seconds);
  config.track = sounds.music?.file || null;
  config.narration = sounds.voice?.file || null;
  if (!Number.isInteger(config.seconds) || config.seconds < 5 || config.seconds > 60) {
    throw new Error('时长请填写 5 到 60 之间的整数');
  }
  return config;
}
function mediaForm(assets = state.assets) {
  const form = new FormData();
  if (state.demo) {
    form.append('demo', state.demo === 'story' ? 'story' : 'yes');
  } else {
    if (assets.some(a => a.id)) {
      form.append('slots', JSON.stringify(assets.map(a => a.id || null)));
    }
    assets.filter(a => a.file).forEach(a => form.append('media', a.file));
  }
  return form;
}
function showTreatment(polished) {
  $('polished').value = polished;
  $('treatment').hidden = false;
  $('treatment').open = true;
  $('replan').disabled = true;
}
async function generate(revision = '', localStory = null) {
  const goal = $('prompt').value;
  const standard = !localStory && standardCut();
  const mixCount = standard ? Number($('batchSize').value) : 1;
  const quick = standard && (mixCount > 1 || $('cutMode').value === 'local');
  const automatic = quick || Boolean(localStory) || $('autoPlan').checked;
  if (!(revision || goal).trim()) {
    throw new Error('请先写下视频目标');
  }
  if (!state.assets.length && !studio.auto) {
    useLibrary(true);
    drawAssets();
  }
  if (studio.auto && !studio.picked) {
    const lookup = workflowPanel.search(revision || goal);
    await pickFromLibrary(revision || goal, automatic || standard ? lookup : null);
  }
  const trial = standard && Boolean(trialSelection());
  const local = quick || trial;
  const auto = automatic || trial;
  if (!auto && studio.placement !== 'free' && studio.actor) {
    throw new Error('指定模特需要开启 AI 润色与分镜，或取消指定后手动安排镜头');
  }
  if (!state.assets.length) {
    throw new Error('请先导入商品素材');
  }
  if (auto && !state.demo && !document.body.classList.contains('advanced') && !studio.customized) {
    startGuanghe();
  }
  const art = auto && $('artMode').value !== 'off';
  if (art && $('artMode').value === 'product' && !studio.reference) {
    throw new Error('请指定一张商品图或视频帧作为参考');
  }
  const inputs = auto ? state.assets.filter(item => !item.companion) : state.assets;
  const brief = {
    ...settings(), prompt: revision || goal, names: inputs.map(a => a.name),
    ...(localStory ? { local_story: localStory } : {}),
    visual: $('visual').checked,
    strict_sources: standard, local_cut: local, preview_only: trial,
    mix_count: mixCount, common_shots: local && $('useShared').checked &&
      !(studio.auto && $('scope').value.trim()),
    fill_from_library: !state.suppressedCompanion,
    additions: art ? Number($('artCount').value) : 0,
    share_copy: auto && studio.placement !== 'free' && $('shareCopy').checked,
    talent: auto && studio.placement !== 'free' && $('talent').value !== '' ?
      Number($('talent').value) : null,
    scene_mode: art ? $('artMode').value : 'atmosphere',
  };
  let plan;
  if (auto) {
    brief.prompt = marketPrompt(brief.prompt);
  }
  const trace = workflowPanel.begin(brief, inputs, auto);
  if (!auto) {
    plan = await request('/plan', JSON.stringify(brief));
  }
  if (auto || plan.edit.shots.some(shot => shot.query)) {
    const form = mediaForm(inputs);
    form.append('brief', JSON.stringify(brief));
    const previous = $('notes').textContent;
    $('notes').textContent = localStory ? '正在核对本机实拍剪辑单…' : auto ? '正在核对原声和画面、挑选实拍动作并编排文案，首次分析稍慢…' :
      '本机正在抽帧，按提示词比对画面…';
    $('plan').textContent = trial ? '本机试剪中…' : local ? '本机编排中…' : auto ? 'AI 规划中…' : '正在选镜…';
    studioStatus($('notes').textContent);
    try {
      plan = await request(auto ? '/compose' : '/match', form, trace);
    } finally {
      $('notes').textContent = previous;
      planMode();
    }
  }
  const { edit, notes } = plan;
  workflowPanel.planned(plan);
  state.inspectedPlan = standard && edit.review && !edit.local_animation &&
    Boolean(plan.workflow?.inventory?.[0]?.assetId) && !plan.workflow?.local;
  state.batchPlan = local;
  if ($('prompt').value !== goal) {
    throw new Error('提示词已更新，请重新生成分镜');
  }
  if (auto) {
    if (plan.companions?.length || inputs.length !== state.assets.length) {
      state.assets = inputs.concat((plan.companions || []).map(item => ({
        ...libraryAsset(item), companion: true,
      })));
      drawAssets();
    }
    await prepareCrops(edit);
    if (closeups.size) {
      const index = notes.findIndex(note => note.startsWith('自带文案的海报'));
      if (index >= 0) {
        notes[index] = '请核对每镜商品特写和台词，完整海报不叠字幕，可逐镜切换。';
      }
    }
    showTreatment(plan.polished);
    if (localStory) {
      $('replan').disabled = true;
    }
    if (state.demo === 'story') {
      releaseVoice();
    }
    if (!plan.match) {
      notes.push('按导入顺序分配素材，请核对画面。');
    }
  }
  state.shots = edit.shots;
  state.dirty = false;
  fields.forEach(key => { $(key).value = edit[key]; });
  switches.forEach(key => { $(key).checked = edit[key]; });
  if (sounds.voice && !/无配音|静音|无声|不要配音/.test(brief.prompt)) {
    $('voice').checked = true;
  }
  drawShots();
  $('shots').scrollTop = 0;
  if (art) {
    notes.unshift('已规划新画面，点击生成单镜或一键生成视频时才会生图。');
  }
  $('notes').textContent = notes.join(' ') || '按提示词和文件名匹配，点击文案可修改。';
  modified();
  if (plan.strategy) {
    state.lookup = plan.strategy.lookup || '';
    state.canRetryFootage = Boolean(plan.strategy.retry_footage);
    state.localAnimation = edit.local_animation;
    const { benefit, product, buyer, problem, evidence, missing } = plan.strategy;
    $('benefit').textContent = '本片主打 · ' + benefit;
    if (plan.strategy.sources) {
      $('benefit').textContent += ' · ' + plan.strategy.sources.split(' · ')[0];
    }
    const lines = [state.lookup, plan.strategy.sources, product, buyer + ' · ' + problem, evidence, missing];
    $('evidence').replaceChildren(...lines.filter(Boolean).map(text => create('p', '', text)));
    $('review').textContent = '';
    $('selling').open = false;
    $('selling').hidden = false;
  }
}
async function example() {
  resetStudio();
  clearSounds();
  state.assets.forEach(a => {
    if (a.file) {
      URL.revokeObjectURL(a.url);
    }
  });
  state.demo = true;
  state.assets = state.sample.files.map(name => ({
    name, url: '/demo/' + name, video: name.endsWith('.mp4'),
    poster: '/demo/' + name.replace('.mp4', '.jpg'),
  }));
  const sceneDemo = state.sample.ai && state.sample.sceneDemo;
  const samplePlan = await request(sceneDemo ? '/web/scene-plan.json' : '/web/cup-plan.json');
  state.initialGoal = state.sample.ai ? samplePlan.goal : state.sample.prompt;
  $('prompt').value = state.initialGoal;
  $('autoPlan').checked = state.sample.ai;
  $('visual').checked = true;
  $('seconds').value = '15';
  $('seconds').disabled = false;
  $('timing').value = 'even';
  $('ratio').value = '9:16';
  $('fit').value = state.sample.ai ? samplePlan.edit.fit : 'cover';
  switches.forEach(key => { $(key).checked = true; });
  drawAssets();
  invalidate();
  if (state.sample.ai) {
    state.shots = samplePlan.edit.shots;
    showTreatment(samplePlan.polished);
  } else {
    const { edit } = await request('/plan', JSON.stringify({
      ...settings(), prompt: state.sample.prompt, names: state.sample.files,
    }));
    state.shots = edit.shots;
  }
  state.dirty = false;
  drawShots();
  $('notes').textContent = state.sample.ai ? 'AI 分镜示例，已人工校对画面和台词。换个目标即可重新规划。' :
    '示例按预设顺序展示。运行「设置 AI 密钥」可开启自动规划。';
  if (sceneDemo) {
    $('notes').textContent = '第 4 镜用视频帧生成办公场景。导出示例复用这张图，不会再次生成。';
    preview('/web/随行杯-智能剪辑.mp4', '示例 · 含 AI 画面');
  } else {
    preview(state.sample.ai ? '/web/通勤随行杯.mp4' : '/demo/随行杯样片.mp4', '示例成片');
  }
}
function showProgress(message, percent) {
  workspace.previewChanged(null);
  $('player').hidden = true;
  $('player').pause();
  $('empty').hidden = true;
  $('loading').hidden = false;
  $('progressText').textContent = message;
  $('loading').querySelector('progress').value = percent;
  $('download').hidden = true;
  $('format').textContent = '';
  $('previewLabel').textContent = '剪辑中';
}
async function watch(key, currentEdit = false) {
  for (let i = 0; i < 1200; i += 1) {
    await new Promise(resolve => { setTimeout(resolve, 850); });
    let job;
    try {
      job = await request('/jobs/' + key);
    } catch (err) {
      if (err.status === 404) {
        localStorage.removeItem('activeJob');
        throw err;
      }
      if (i < 6) {
        continue;
      }
      throw new Error('暂时失去连接，请恢复服务后刷新页面查询原任务');
    }
    if (job.state === 'ready' || job.state === 'failed') {
      localStorage.removeItem('activeJob');
      if (job.state === 'failed') {
        workflowPanel.failed(new Error(job.message), job.timeline);
        throw new Error(job.message);
      }
      const timing = job.timing;
      workflowPanel.finished(job);
      if (currentEdit && timing?.selectedShots) {
        state.shots = timing.selectedShots;
        drawShots();
        state.dirty = true;
        $('confirmInputs').checked = false;
      }
      if (currentEdit && timing?.cuts?.length === state.shots.length + 1) {
        showShotTimes(timing.cuts);
        $('review').textContent = timing.review || '';
        state.retryFootage = !$('selling').hidden && state.canRetryFootage &&
          timing.sources?.every(item => item.type === '图片') && !state.localAnimation;
      }
      const summary = timing?.review?.split('。')[0];
      const label = timing?.review?.includes('实拍动作不足') ?
        '图文预览 · ' + (currentEdit && !$('selling').hidden && state.lookup || '实拍动作不足') : summary;
      const status = timing?.quality?.status || '待复核';
      preview('/output/' + job.file, status + ' · ' + (label || '已保存到本机'));
      $('download').download = status + '-' + job.file;
      workspace.saved(job, $('prompt').value.trim());
      if (timing?.batch) {
        const batch = timing.batch;
        const text = batch.mixed ?
          '已保存 ' + batch.files.length + ' 版，其中 ' + batch.previews + ' 版仅供预览。可在成片记录切换对比。' :
          timing.sources?.some(item => item.previewOnly) && !batch.accepted ?
          '试剪已保存，未通过本机初检。请在成片记录查看原片和质检详情。' :
          '目标 ' + batch.requested + ' 条，本机初检通过 ' + batch.accepted + ' 条。' +
          (batch.shortfall || '在成片记录中查看本批视频。');
        $('review').textContent = text;
        notify(text);
        return;
      }
      notify(timing?.seconds ? '已生成 ' + timing.seconds + ' 秒视频。' : '已生成 MP4，可在成片记录中查看。');
      return;
    }
    showProgress(job.message, job.percent);
    workflowPanel.progress(job.message, job.percent);
  }
  throw new Error('仍未确认导出结果，请刷新页面查询原任务');
}
async function render() {
  const previous = localStorage.getItem('activeJob');
  if (previous) {
    await watch(previous);
    return;
  }
  if (state.dirty) {
    await generate();
  } else if (!$('treatment').hidden && !$('replan').disabled) {
    await generate($('polished').value.trim());
  } else if (state.retryFootage && $('autoPlan').checked && !studio.customized &&
      !document.body.classList.contains('advanced') && !state.suppressedCompanion) {
    await generate();
  }
  const checked = standardCut() && state.inspectedPlan && !$('selling').hidden;
  if (standardCut() && state.batchPlan && Number($('batchSize').value) > 1 && !checked) {
    throw new Error('当前分镜没有可复用的候选实拍，请重新输入目标并生成。');
  }
  const edit = {
    ...settings(), shots: state.shots, review: !$('selling').hidden,
    auto_check: Boolean(checked),
    batch_size: checked && state.batchPlan ? Number($('batchSize').value) : 1,
    keep_originals: $('keepOriginals').checked && state.assets.some(asset => asset.file),
    confirmed_inputs: Boolean(checked && !studio.auto && $('confirmInputs').checked),
    local_animation: !$('selling').hidden && Boolean(state.localAnimation),
  };
  for (const [index, shot] of state.shots.entries()) {
    if (shot.scene_prompt && !shot.generated) {
      await makeScene(index);
    }
  }
  $('studioStatus').hidden = true;
  const form = mediaForm(exportAssets());
  form.append('edit', JSON.stringify(edit));
  showProgress('正在读取素材', 1);
  const key = crypto.randomUUID().replaceAll('-', '');
  localStorage.setItem('activeJob', key);
  workflowPanel.exporting();
  try {
    await request('/jobs/' + key, form, workflowPanel.key());
  } catch (err) {
    if (err.status && err.status < 500) {
      localStorage.removeItem('activeJob');
      throw err;
    }
  }
  await watch(key, true);
}
async function busy(fn) {
  lock(true);
  try {
    await fn();
  } catch (err) {
    workflowPanel.failed(err);
    if (!$('loading').hidden) {
      preview(null);
    }
    handle(err);
  } finally {
    lock(false);
  }
}
function dialog(title, ...content) {
  $('player').pause();
  $('recordsPlayer').pause();
  $('flowBody').querySelectorAll('video').forEach(video => video.pause());
  $('dialogTitle').textContent = title;
  $('content').replaceChildren(...content);
  $('dialog').showModal();
}
async function runFieldExample(sample) {
  if (localStorage.getItem('activeJob')) {
    throw new Error('上次导出结果尚未确认，请先刷新查询');
  }
  resetStudio();
  clearSounds();
  startGuanghe();
  useItems([sample.item]);
  $('prompt').value = sample.goal;
  $('chars').textContent = sample.goal.length + ' / 1200';
  await generate('', sample.product);
  await render();
}
function init() {
  workflowPanel.init();
  initStudio();
  document.querySelectorAll('i[data-icon]').forEach(el => icon(el.dataset.icon, el));
  $('add').onclick = () => $('files').click();
  $('files').onchange = () => {
    addFiles($('files').files);
    $('files').value = '';
  };
  $('drop').ondragover = event => {
    event.preventDefault();
    $('drop').classList.add('over');
  };
  $('drop').ondragleave = () => $('drop').classList.remove('over');
  $('drop').ondrop = event => {
    event.preventDefault();
    $('drop').classList.remove('over');
    addFiles(event.dataTransfer.files);
  };
  $('batchSize').onchange = () => {
    if (Number($('batchSize').value) > 1) {
      $('cutMode').value = 'local';
    }
    invalidate();
  };
  $('useShared').onchange = invalidate;
  $('cutMode').onchange = () => {
    if ($('cutMode').value === 'ai') {
      $('batchSize').value = '1';
    }
    if (studio.auto) {
      studio.picked = false;
    }
    invalidate();
  };
  $('example').onclick = () => {
    if (!state.demo && state.assets.length) {
      const confirm = create('button', 'primary', '替换为示例');
      confirm.onclick = () => {
        $('dialog').close();
        busy(example);
      };
      dialog('载入示例', create('p', '', '将替换当前素材和分镜，已导出的成片会保留。'), confirm);
    } else {
      busy(example);
    }
  };
  $('prompt').oninput = () => {
    if (state.assets.some(item => item.companion)) {
      state.assets = state.assets.filter(item => !item.companion);
      drawAssets();
    }
    if (studio.auto) {
      studio.picked = false;
      drawAssets();
    }
    releaseVoice();
    invalidate();
  };
  $('autoPlan').onchange = () => {
    if (!$('autoPlan').checked) {
      $('artMode').value = 'off';
      clearReference();
    }
    invalidate();
  };
  $('polished').oninput = () => {
    $('replan').disabled = !$('polished').value.trim();
  };
  $('replan').onclick = () => busy(() => generate($('polished').value.trim()));
  $('visual').onchange = invalidate;
  $('timing').onchange = () => {
    $('seconds').disabled = showcase();
    if (showcase()) {
      $('seconds').value = '22';
      if (state.demo && $('prompt').value === state.sample.prompt) {
        $('prompt').value = state.sample.prompt.replace('15秒', '22秒');
      }
    } else if ($('timing').value === 'beat') {
      $('music').checked = true;
    }
    invalidate();
    if (showcase()) {
      $('notes').textContent = '按公开示例取 22 秒。点击生成分镜，核对 6 个镜头。';
    }
  };
  [...fields, ...switches].forEach(key => {
    $(key).oninput = () => {
      modified();
      if (key !== 'timing') {
        refreshTime();
      }
    };
  });
  $('append').onclick = () => {
    if (state.shots.length >= 20) {
      notify('最多支持 20 个镜头');
      return;
    }
    state.shots.push({ source: state.shots.length % state.assets.length, text: '' });
    changeList();
    $('shots').lastElementChild.scrollIntoView({ block: 'nearest' });
  };
  $('inspectPlan').onclick = () => $('plan').click();
  $('plan').onclick = () => busy(() => {
    const revised = !$('treatment').hidden && !$('replan').disabled;
    return generate(revised ? $('polished').value.trim() : '');
  });
  $('render').onclick = () => {
    if (state.demo !== 'story' && /奶龙的?一生/.test($('prompt').value) &&
        (state.demo || state.assets.every(asset => !asset.video))) {
      const open = create('button', 'primary', '载入完整动画');
      const keep = create('button', '', '只剪当前素材');
      open.onclick = () => {
        $('dialog').close();
        busy(loadFilm);
      };
      keep.onclick = () => {
        $('dialog').close();
        busy(render);
      };
      const actions = create('div', 'row');
      actions.append(open, keep);
      dialog('奶龙的一生 · 36 秒动画', create('p', '',
        '可载入已经制作好的 9 段动画和配音，替换当前未保存的分镜。只剪当前素材不会生成角色动作。'), actions);
      return;
    }
    busy(render);
  };
  $('help').onclick = () => dialog('提示词怎么写', $('instructions').content.cloneNode(true));
  const showGuide = () => {
    const doc = $('sources').content.cloneNode(true);
    state.sample.showcase.forEach(([label, low, high]) => {
      const [angle, action] = label.split(' · ');
      const row = create('tr');
      row.append(create('td', '', action), create('td', '', angle),
        create('td', '', low + '–' + high + ' 秒'));
      doc.querySelector('tbody').append(row);
    });
    dialog('选镜、节奏与拍摄依据', doc);
  };
  $('reference').onclick = showGuide;
  $('guide').onclick = showGuide;
  $('close').onclick = () => $('dialog').close();
  workspace.init();
  busy(async () => {
    state.sample = await request('/setup');
    $('ghStage').hidden = !state.sample.guangheStage;
    if (window.jianxuWorks) {
      $('ghStage').textContent = '选品填表';
    }
    $('cutMode').value = 'local';
    $('cutMode').querySelector('[value="ai"]').disabled = !state.sample.ai;
    if (new URLSearchParams(location.search).get('film') === 'star' && state.sample.story) {
      await loadFilm();
    } else {
      newProject();
      if (!localStorage.getItem('activeJob')) {
        await workspace.restore();
      }
    }
    const active = localStorage.getItem('activeJob');
    if (active) {
      showProgress('正在查询上次剪辑', 1);
      const keepPage = ['#films', '#shots', '#review', '#ledger'].includes(location.hash.split('?')[0]);
      workflowPanel.exporting(!keepPage);
      if (keepPage) {
        workspace.route();
      }
      await watch(active);
      $('previewLabel').textContent = '上次导出 · ' + $('previewLabel').textContent;
    } else if (location.hash && !document.body.classList.contains('inSearch')) {
      workspace.route();
    } else if (new URLSearchParams(location.search).get('film') === 'beans') {
      openBeanCases();
    }
  });
}

function showSounds() {
  $('attached').replaceChildren();
  for (const kind of ['music', 'voice']) {
    const entry = sounds[kind];
    if (entry) {
      const strip = create('div', 'row attached');
      const link = create('a', 'text', entry.label);
      link.href = '/audio/' + entry.file;
      link.download = entry.file;
      strip.append(link, button('x', '移除音频', () => {
        sounds[kind] = null;
        showSounds();
        refreshTime();
        modified();
      }));
      $('attached').append(strip);
    }
  }
}
function releaseVoice() {
  if (sounds.voice) {
    sounds.voice = null;
    showSounds();
    notify('分镜已更改，已切回按镜头配音。');
  }
}
function clearSounds() {
  sounds.music = null;
  sounds.voice = null;
  showSounds();
}
async function loadFilm() {
  resetStudio();
  const data = await request('/story/plan');
  state.assets.forEach(a => {
    if (a.file) {
      URL.revokeObjectURL(a.url);
    }
  });
  state.demo = 'story';
  state.assets = data.titles.map((name, i) => ({
    name: name + '.mp4', url: '/story/' + i, video: true,
  }));
  state.shots = data.lines.map((text, i) => ({ source: i, text }));
  state.dirty = false;
  $('prompt').value = '奶龙的一生 · 星星灯。36秒竖屏，按导入顺序。\n' +
    data.lines.map(line => '“' + line + '”').join('');
  state.initialGoal = $('prompt').value;
  $('treatment').hidden = true;
  $('autoPlan').checked = state.sample.ai;
  planMode();
  $('chars').textContent = $('prompt').value.length + ' / 1200';
  $('visual').checked = false;
  $('seconds').value = '36';
  $('seconds').disabled = false;
  $('timing').value = 'even';
  $('ratio').value = '9:16';
  $('fit').value = 'cover';
  switches.forEach(key => { $(key).checked = true; });
  sounds.music = { file: data.music, label: '星星灯 · 原创配乐', bpm: 120 };
  sounds.voice = { file: data.voice, label: '星星灯 · 故事旁白' };
  showSounds();
  drawAssets();
  drawShots();
  $('notes').textContent = '本片由 9 个三维动画镜头组成。保存 MP4 可下载原版，修改文案后可重新剪辑。';
  preview('/story', '奶龙的一生 · 星星灯');
  $('download').download = '奶龙的一生-星星灯.mp4';
}
function chooseFilm() {
  if (!state.demo && state.assets.length) {
    const confirm = create('button', 'primary', '载入九镜动画');
    confirm.onclick = () => {
      $('dialog').close();
      busy(loadFilm);
    };
    dialog('奶龙的一生', create('p', '', '会替换当前未保存的素材与分镜。已导出的视频将保留。'), confirm);
  } else {
    busy(loadFilm);
  }
}
$('film').onclick = chooseFilm;
$('research').onclick = () => dialog('工作流的公开依据',
  $('researchInfo').content.cloneNode(true));
if (['18726', '18727', '18728', '18729'].includes(location.port) && !localStorage.getItem('activeJob')) {
  location.replace('http://127.0.0.1:18730/' + location.search + location.hash);
} else {
  init();
}

const flowNames = {
  script: 'AI 剧本', edit: '剪辑提示词', draw: '绘图提示词', music: '生成音乐', voice: '生成旁白',
};
const flowDescriptions = {
  script: '写一个主题，让 AI 把故事拆成画面和台词。确认后可以应用到当前素材。',
  edit: '写清要展示的内容、顺序和卖点，生成剪辑台能直接使用的提示词。',
  draw: '写下角色、画风和故事，生成逐镜绘图提示词。可复制或下载文字，不会生成图片。',
  music: '选择配器、速度和时长。每次生成会改变旋律，可先试听再用于视频。',
  voice: '输入需要朗读的台词，合成一条连续旁白。应用后将替换逐镜配音。',
};
let lastFile;
let working = false;
function promptFor(script, seconds) {
  const targets = script.scenes.map(s => s.visual.replace(/[，,、。；;|→>\n“”"]/g, ' '));
  const speech = script.scenes.map(s => '“' + s.narration.replace(/[“”"\n]/g, '') + '”');
  return seconds + '秒，' + targets.length + '个镜头。画面：' + targets.join('、') + '。\n' +
    speech.join('');
}
function displayDraft(data, mode, seconds) {
  const text = data.scenes.map((s, i) => {
    const shot = '镜头 ' + (i + 1) + '  ' + s.visual;
    return mode === 'draw' ? shot : shot + '\n旁白  ' + s.narration;
  }).join('\n\n');
  const prompt = promptFor(data, seconds);
  const result = mode === 'edit' ? prompt : data.title + '\n\n' + text;
  $('writing').value = result;
  $('writing').hidden = false;
  if (lastFile) {
    URL.revokeObjectURL(lastFile);
  }
  lastFile = URL.createObjectURL(new Blob([result], { type: 'text/plain;charset=utf-8' }));
  $('saveWork').href = lastFile;
  $('saveWork').download = flowNames[mode] + '.txt';
  $('applyWork').hidden = mode === 'draw';
  $('applyWork').textContent = '应用到剪辑台';
  $('applyWork').onclick = () => {
    if (prompt.length > 1200) {
      $('feedback').textContent = '提示词太长，请下载后精简至 1200 字。';
      return;
    }
    $('dialog').close();
    $('prompt').value = prompt;
    $('autoPlan').checked = false;
    $('artMode').value = 'off';
    clearReference();
    $('visual').checked = true;
    $('timing').value = 'even';
    $('seconds').disabled = false;
    $('seconds').value = seconds;
    sounds.voice = null;
    showSounds();
    $('voice').checked = true;
    $('subtitles').checked = true;
    invalidate();
    if (state.demo) {
      notify('已应用。请导入对应素材再剪辑，当前为示例素材。');
    } else {
      busy(generate);
    }
  };
}
function displayAudio(data, spec) {
  const { kind, bpm, style } = spec;
  const src = '/audio/' + data.file;
  $('soundPlayer').hidden = false;
  $('soundPlayer').src = src;
  $('saveWork').href = src;
  $('saveWork').download = data.file;
  $('applyWork').onclick = () => {
    const label = kind === 'music' ? style + ' · ' + bpm + ' BPM' : '合成旁白';
    sounds[kind] = { file: data.file, label: label + ' · ' + data.length + ' 秒', bpm };
    $(kind).checked = true;
    showSounds();
    refreshTime();
    modified();
    $('dialog').close();
    notify('已选用' + label + '，点击一键生成视频生成新视频。');
  };
}
async function createWork(kind, remote) {
  if (working) {
    return;
  }
  const idea = $('idea').value.trim();
  const seconds = Number($('duration').value);
  if (kind !== 'music' && !idea) {
    $('feedback').textContent = '请先输入内容。';
    return;
  }
  const spec = {
    kind, seconds, bpm: Number($('bpm').value), speed: Number($('speed').value),
    style: $('style').value, seed: Math.floor(Math.random() * 1000000), text: idea,
  };
  if (!Number.isInteger(seconds) || seconds < 5 || seconds > 60 ||
    !Number.isInteger(spec.bpm) || spec.bpm < 60 || spec.bpm > 180 ||
    spec.speed < .75 || spec.speed > 1.3) {
    $('feedback').textContent = '时长为 5–60 整秒，BPM 为 60–180 整数，语速为 0.75–1.3。';
    return;
  }
  const body = remote ? { idea, seconds, mode: kind, model: $('model').value, style: spec.style } : spec;
  working = true;
  $('execute').disabled = true;
  $('applyWork').disabled = true;
  $('close').disabled = true;
  $('feedback').textContent = remote ? '正在请求模型…' : '正在本机合成…';
  const controls = $('flowBody').querySelectorAll('select,input,#idea');
  controls.forEach(el => { el.disabled = true; });
  try {
    const data = await request(remote ? '/director' : '/sound', JSON.stringify(body));
    if (remote) {
      displayDraft(data, kind, seconds);
      $('feedback').textContent = '已生成 ' + data.scenes.length + ' 镜，请核对内容';
    } else {
      displayAudio(data, spec);
      $('feedback').textContent = '已合成 ' + data.length + ' 秒';
    }
    $('deliverable').hidden = false;
    $('deliverable').scrollIntoView({ block: 'nearest' });
  } catch (err) {
    $('feedback').textContent = err instanceof TypeError ? '连接中断，未自动重试' : err.message;
  } finally {
    working = false;
    controls.forEach(el => { el.disabled = false; });
    $('execute').disabled = false;
    $('applyWork').disabled = false;
    $('close').disabled = false;
  }
}
function openFlow(kind) {
  if (!state.sample) {
    return;
  }
  const remote = ['script', 'draw', 'edit'].includes(kind);
  dialog(flowNames[kind], $('creativeTool').content.cloneNode(true));
  $('flowDesc').textContent = flowDescriptions[kind];
  $('idea').hidden = kind === 'music';
  $('idea').maxLength = kind === 'voice' ? 240 : 1200;
  $('idea').value = kind === 'voice' ? state.shots.map(s => s.text).join('\n').slice(0, 240) :
    $('prompt').value;
  $('idea').placeholder = '例如，奶龙的一生。从追逐星星，到为小朋友点亮星星灯。';
  $('duration').value = $('seconds').value || 15;
  $('duration').parentElement.hidden = kind === 'voice';
  $('model').parentElement.hidden = !remote;
  $('style').parentElement.hidden = kind === 'voice';
  $('speed').parentElement.hidden = kind !== 'voice';
  $('bpm').parentElement.hidden = kind !== 'music';
  const styles = remote ? ['故事短片', '商品实拍', '开箱测评', '口播带货', '温暖动画'] :
    state.sample.styles;
  styles.forEach(item => $('style').add(new Option(item, item)));
  state.sample.models.forEach(item => $('model').add(new Option(item, item)));
  $('privacy').textContent = remote ?
    '点击生成会把上方文字和参数发给 106.52.53.162，可能产生接口费用。图片和视频不上传。' :
    '仅在本机合成 WAV，文件保存在项目的 audio 文件夹。请试听后再使用。';
  if (remote && !state.sample.ai) {
    $('privacy').textContent = '未配置远程模型，请先运行「设置 AI 密钥」。';
    $('execute').disabled = true;
  }
  $('execute').onclick = () => createWork(kind, remote);
  $('flowBody').oninput = () => {
    $('deliverable').hidden = true;
    $('soundPlayer').pause();
    $('feedback').textContent = '';
  };
  $('dialog').oncancel = event => {
    if (working) {
      event.preventDefault();
    }
  };
}
$('dialog').onclose = () => $('soundPlayer')?.pause();
document.querySelectorAll('[data-flow]').forEach(el => {
  el.onclick = () => openFlow(el.dataset.flow);
});
