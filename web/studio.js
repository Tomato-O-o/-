'use strict';

const studio = { auto: false, picked: false, customized: false, reference: null, jobs: new WeakMap() };
const transitionChoices = [
  ['cut', '直切'], ['dissolve', '叠化'], ['slideleft', '左滑'], ['slideright', '右滑'],
  ['circleopen', '圆形展开'], ['vertopen', '中线展开'], ['hblur', '横向模糊'],
  ['pixelize', '像素切换'], ['fadewhite', '闪白'], ['fadeblack', '淡黑'],
  ['wipeleft', '左擦'], ['smoothup', '平滑上移']
];
const effectChoices = [
  ['clean', '原色'], ['detail', '细节锐化'], ['focus', '由虚入实'],
  ['vignette', '暗角聚焦'], ['warm', '暖调'], ['mono', '黑白']
];

function studioStatus(message) {
  $('studioStatus').hidden = false;
  $('studioStatus').textContent = message;
}
function useLibrary(active) {
  studio.auto = active;
  studio.lookup = null;
  studio.picked = false;
  $('directPick').setAttribute('aria-pressed', String(!active));
  $('autoPick').setAttribute('aria-pressed', String(active));
  $('libraryScope').hidden = !active;
  $('add').hidden = active;
  $('drop').hidden = active && !studio.picked;
  $('pickShelf').hidden = active;
}
function clearReference() {
  if (studio.reference) {
    URL.revokeObjectURL(studio.reference.url);
    studio.reference = null;
  }
  $('pickRef').textContent = '指定商品图或视频帧';
}
function resetStudio() {
  showPlacement('free');
  studio.actor = null;
  $('shareCopy').checked = false;
  useLibrary(false);
  clearReference();
  $('artMode').value = 'off';
  $('artCount').value = '1';
  updateArtMode();
}
function libraryAsset(item) {
  const root = '/library/' + item.id;
  return { ...item, url: root + '/media', poster: root + '/thumb' };
}
function useItems(items) {
  if (!items.length || items.length > 24 ||
      items.reduce((sum, item) => sum + item.bytes, 0) > 1024 ** 3) {
    throw new Error('请选择 1 到 24 份素材，合计不超过 1 GB');
  }
  state.assets.filter(a => a.file).forEach(a => URL.revokeObjectURL(a.url));
  if (state.demo) {
    clearSounds();
    startGuanghe();
    if ($('prompt').value === state.initialGoal) {
      $('prompt').value = '';
    }
  }
  state.demo = false;
  state.assets = items.map(libraryAsset);
  state.suppressedCompanion = false;
  studio.picked = true;
  $('drop').hidden = false;
  preview(null);
  drawAssets();
  invalidate();
}
async function pickFromLibrary(goal, workflowId) {
  const original = $('prompt').value;
  if (!goal.trim()) {
    throw new Error('请先在下方填写商品名称或商品信息');
  }
  studioStatus('正在本机按商品信息匹配视频标签和画面…');
  const group = $('scope').value.trim();
  const limit = Math.min(24, Math.max(6, Math.ceil(settings().seconds / 3)));
  const standard = standardCut();
  const ratio = $('ratio').value;
  const fit = $('fit').value;
  const items = await request('/library/select', JSON.stringify({
    goal, group, limit, strict_sources: standard, preview_fallback: standard,
    ratio, fit,
  }), workflowId);
  if (original !== $('prompt').value || group !== $('scope').value.trim() ||
      ratio !== $('ratio').value || fit !== $('fit').value || standard !== standardCut()) {
    throw new Error('选材条件已更改，请重新匹配。');
  }
  useItems(items);
  studio.lookup = workflowId || null;
  const tags = [...new Set(items.flatMap(item => item.productTags || []))];
  const confirmed = [...new Set(items.map(item => item.confirmedItemId).filter(Boolean))];
  const matchNote = confirmed.length ? ' · 已确认本店商品 ' + confirmed.join('、') : '';
  const warnings = items.filter(item => item.selection?.state === '放大预警').length;
  const supplemented = items.filter(item => item.selection?.supplement);
  const supplementNote = supplemented.length ?
    ' · 补选 ' + supplemented.length + ' 条待核对原片，仅供试剪' : '';
  studioStatus('选中 ' + items.length + ' 条视频' + matchNote + supplementNote + (tags.length ? ' · 商品标签 ' + tags.join('、') : '') +
    (warnings ? ' · ' + warnings + ' 条可能放大过多，建议补充高清原片' : ''));
}

function updateArtMode() {
  const enabled = $('artMode').value !== 'off';
  const product = $('artMode').value === 'product';
  $('artCount').hidden = !enabled;
  $('pickRef').hidden = !product;
  $('artNote').textContent = '可选。用参考图补充使用场景，或生成环境空镜。';
  if (enabled) {
    const data = product ? '场景描述和你选的参考帧' : '场景描述';
    $('artNote').textContent = '生成时将' + data +
      '发给 106.52.53.162，按张请求，可能计费。请核对生成图外观。';
  }
}
function pickReference() {
  if (!state.assets.length || (studio.auto && !studio.picked)) {
    notify('请先导入素材，或选择「按商品匹配」后点「预选素材」');
    return;
  }
  const choose = create('select');
  choose.setAttribute('aria-label', '源文件');
  state.assets.forEach((a, index) => choose.add(new Option(a.name, index)));
  const stage = create('div', 'refStage');
  const note = create('p', 'muted', '可拖动视频进度条选帧。只向指定 AI 发送确认的这张图，不发送整段视频和文件名。');
  const apply = create('button', 'primary', '确认用这张图生成商品场景');
  const refresh = () => {
    const asset = state.assets[Number(choose.value)];
    const media = create(asset.video ? 'video' : 'img');
    apply.disabled = true;
    media.addEventListener(asset.video ? 'loadeddata' : 'load', () => {
      if (stage.firstChild === media) {
        apply.disabled = false;
      }
    });
    media.onerror = () => { note.textContent = '浏览器无法解码此文件，请改用一张商品照片'; };
    media.controls = true;
    media.muted = true;
    media.src = asset.url;
    stage.replaceChildren(media);
    apply.onclick = () => {
      if (asset.video) {
        media.pause();
        if (media.seeking || media.readyState < 2) {
          note.textContent = '正在加载此帧，请稍候';
          return;
        }
      }
      const w = media.videoWidth || media.naturalWidth;
      const h = media.videoHeight || media.naturalHeight;
      if (!w || !h) {
        return;
      }
      const canvas = create('canvas');
      const scale = Math.min(1, 1536 / Math.max(w, h));
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
      canvas.getContext('2d').drawImage(media, 0, 0, canvas.width, canvas.height);
      apply.disabled = true;
      canvas.toBlob(blob => {
        if (!blob || !stage.isConnected || stage.firstChild !== media) {
          return;
        }
        clearReference();
        studio.reference = { blob, url: URL.createObjectURL(blob) };
        const img = create('img');
        img.src = studio.reference.url;
        $('pickRef').replaceChildren(img, '已指定参考画面 · 更换');
        $('dialog').close();
        invalidate();
      }, 'image/png');
    };
  };
  choose.onchange = refresh;
  dialog('指定一张商品参考图', choose, stage, note, apply);
  refresh();
}

function shotThumbnail(shot) {
  if (shot.generated) {
    return thumbnail({ url: '/art/' + shot.generated + '/image', name: 'AI 生成的画面' });
  }
  if (shot.scene_prompt) {
    return create('span', 'thumb waitingArt', '待生成');
  }
  return thumbnail(croppedAsset(shot) || state.assets[shot.source], shot.anchor);
}
async function makeScene(index) {
  const shot = state.shots[index];
  const product = $('artMode').value === 'product';
  if ($('artMode').value === 'off' || (product && !studio.reference)) {
    throw new Error('请先选择补画面方式，使用商品模式时需指定参考图');
  }
  if (!shot.scene_prompt.trim()) {
    throw new Error('请填写场景描述');
  }
  const pending = studio.jobs.get(shot);
  const key = pending || crypto.randomUUID().replaceAll('-', '');
  workflowPanel.image(index, key, 'running');
  studioStatus('正在生成第 ' + (index + 1) + ' 镜画面，请保持本页打开…');
  const url = '/art/' + key;
  if (!pending) {
    const form = new FormData();
    const spec = { prompt: shot.scene_prompt, mode: $('artMode').value,
      ratio: $('ratio').value, allow_reference: product };
    form.append('spec', JSON.stringify(spec));
    if (product) {
      form.append('reference', studio.reference.blob, 'product.png');
    }
    studio.jobs.set(shot, key);
    try {
      await request(url, form);
    } catch (error) {
      if (error.status && error.status < 500) {
        studio.jobs.delete(shot);
        workflowPanel.image(index, key, 'failed');
        throw error;
      }
    }
  }
  for (let i = 0; i < 420; i += 1) {
    const result = await request(url);
    if (result.state === 'ready') {
      studio.jobs.delete(shot);
      state.shots[index].generated = key;
      state.shots[index].anchor = null;
      workflowPanel.image(index, key, 'ready');
      drawShots();
      modified();
      $('notes').textContent = 'AI 图已加入分镜，请核对商品外观、文字和细节。';
      return;
    }
    if (result.state !== 'running') {
      workflowPanel.image(index, key, result.state);
      throw new Error(result.message || '图片状态未知，请查看生成记录和用量');
    }
    await new Promise(resolve => { setTimeout(resolve, 1000); });
  }
  throw new Error('仍在生成，请稍后查询。已生成图片可在本机找回。');
}
function appendArtControls(row, shot, index) {
  if (!shot.scene_prompt && !shot.generated) {
    return;
  }
  const line = create('div', 'artActions');
  const details = create('details', 'artDescription');
  details.append(create('summary', '', shot.generated ? 'AI 生成图 · 查看描述' : 'AI 场景描述'));
  if (shot.scene_prompt) {
    const field = create('textarea');
    field.value = shot.scene_prompt;
    field.maxLength = 600;
    field.readOnly = Boolean(shot.generated);
    field.setAttribute('aria-label', '第 ' + (index + 1) + ' 镜场景描述');
    field.oninput = () => {
      state.shots[index].scene_prompt = field.value || ' ';
      studio.jobs.delete(shot);
    };
    details.append(field);
    details.open = !shot.generated;
  }
  if (shot.generated) {
    const full = create('a', 'text', '查看原图');
    full.href = '/art/' + shot.generated + '/image';
    full.target = '_blank';
    full.rel = 'noopener';
    line.append(full);
  } else {
    const make = create('button', 'text', '生成这张图');
    make.onclick = () => busy(() => makeScene(index));
    line.append(make);
  }
  const reuse = create('button', 'text', '选择已有图');
  reuse.onclick = () => openGallery(index);
  line.append(reuse);
  row.append(details, line);
}
async function openGallery(index = null) {
  const choices = create('div', 'galleryGrid');
  const target = create('select');
  target.setAttribute('aria-label', '要替换的镜头');
  state.shots.forEach((shot, i) => {
    target.add(new Option('替换第 ' + (i + 1) + ' 镜 · ' + (shot.purpose || shot.text), i));
  });
  target.hidden = !state.shots.length;
  target.value = index ?? 0;
  const note = create('p', 'muted', '读取图片中…');
  dialog('已生成图片', target, note, choices);
  try {
    const keys = await request('/art');
    note.textContent = keys.length ? '点击原图可放大。应用已有图不会重复请求 AI。' :
      '还没有生成图片。可在「AI 补画面」选择生成方式。';
    for (const key of keys) {
      const card = create('div');
      const link = create('a');
      link.href = '/art/' + key + '/image';
      link.target = '_blank';
      link.rel = 'noopener';
      const img = create('img');
      img.src = link.href;
      img.loading = 'lazy';
      img.alt = '查看已生成的场景原图';
      link.append(img);
      const apply = create('button', '', '应用此图');
      apply.hidden = target.hidden;
      apply.onclick = () => {
        const shot = state.shots[Number(target.value)];
        shot.generated = key;
        shot.scene_prompt = '';
        shot.anchor = null;
        shot.motion = 'push';
        $('dialog').close();
        drawShots();
        modified();
      };
      card.append(link, apply);
      choices.append(card);
    }
  } catch (error) {
    note.textContent = error.message;
  }
}
function initStudio() {
  initMarket();
  $('directPick').onclick = () => {
    if (studio.auto) {
      useLibrary(false);
      drawAssets();
      invalidate();
    }
  };
  $('autoPick').onclick = () => {
    if (studio.auto) {
      return;
    }
    if (state.demo) {
      if ($('prompt').value === state.initialGoal) {
        $('prompt').value = '';
      }
      $('visual').checked = true;
    }
    useLibrary(true);
    clearReference();
    drawAssets();
    invalidate();
    $('prompt').focus();
  };
  $('scope').oninput = () => {
    studio.picked = false;
    clearReference();
    drawAssets();
    invalidate();
  };
  $('pickNow').onclick = () => busy(async () => {
    const key = crypto.randomUUID().replaceAll('-', '');
    const goal = $('prompt').value;
    await pickFromLibrary(goal, key);
    const search = await request('/selection/' + key);
    if (studio.picked && studio.lookup === key && goal === $('prompt').value) {
      workflowPanel.preselected(goal, state.assets, search);
      notify('预选完成，选中 ' + search.picked + ' 条视频。可在工作流查看匹配依据。');
    }
  });
  $('artMode').onchange = () => {
    if ($('artMode').value !== 'off') {
      $('autoPlan').checked = true;
    }
    if ($('artMode').value !== 'product') {
      clearReference();
    }
    invalidate();
  };
  $('artCount').onchange = invalidate;
  $('pickRef').onclick = pickReference;
  $('artHistory').onclick = () => openGallery();
}
