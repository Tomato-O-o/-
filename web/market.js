'use strict';

const placements = {
  main: ['淘宝主图', '3:4', 15, '直接亮商品，再给卖点证据。默认无旁白。'],
  feed: ['逛逛种草', '9:16', 18, '从人物和生活问题切入，展示用法。'],
  detail: ['详情讲解', '3:4', 27, '依次回答外观、规格和使用方法。'],
  free: ['自定义', '9:16', 15, '选用途自动安排画幅、时长和脚本重点。']
};

function marketPrompt(goal) {
  if (!studio.actor?.breakfast || studio.placement === 'free') {
    return goal;
  }
  const context = '人物在厨房准备早餐，不能声称模特拿着或使用本商品。';
  return goal.length + context.length + 1 <= 1200 ? goal + '\n' + context : goal;
}

// Measure local texture in small tiles. Avoid the top headline and favor a
// central product surface. A user can restore the full poster on each shot.
function focalPoint(image) {
  const canvas = create('canvas');
  canvas.width = 96;
  canvas.height = 96;
  const ctx = canvas.getContext('2d');
  ctx.drawImage(image, 0, 0, 96, 96);
  const pixels = ctx.getImageData(0, 0, 96, 96).data;
  let sx = 0;
  let sy = 0;
  let total = 0;
  for (let y = 40; y < 88; y += 1) {
    for (let x = 8; x < 88; x += 1) {
      const i = (y * 96 + x) * 4;
      const texture = Math.min(60, Math.abs(pixels[i] - pixels[i + 4]));
      const weight = (texture + 3) * (1 - Math.abs(x - 48) / 56);
      sx += x * weight;
      sy += y * weight;
      total += weight;
    }
  }
  return [sx / total / 96, sy / total / 96];
}
async function reframe(index, ratio) {
  const asset = state.assets[index];
  const image = new Image();
  image.src = asset.url;
  await image.decode();
  const [x, y] = focalPoint(image);
  const [rw, rh] = ratio.split(':').map(Number);
  const w = image.naturalWidth;
  const h = image.naturalHeight;
  const ch = Math.min(h * 0.56, w * 0.84 * rh / rw);
  const cw = ch * rw / rh;
  const left = Math.max(0, Math.min(w - cw, w * x - cw / 2));
  const top = Math.max(h * 0.4, Math.min(h - ch, h * y - ch / 2));
  const canvas = create('canvas');
  canvas.width = Math.round(cw);
  canvas.height = Math.round(ch);
  canvas.getContext('2d').drawImage(image, left, top, cw, ch, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  if (!blob) {
    throw new Error('无法提取特写，请保留原画面');
  }
  const file = new File([blob], '局部特写.png', { type: 'image/png' });
  return { file, name: file.name, url: URL.createObjectURL(file), video: false };
}
const closeups = new Map();
function removeCrops() {
  closeups.forEach(asset => URL.revokeObjectURL(asset.url));
  closeups.clear();
}
async function prepareCrops(edit) {
  removeCrops();
  if (edit.placement === 'free' || state.demo) {
    return;
  }
  const candidates = edit.shots.filter(shot => shot.poster && !shot.generated);
  for (const [i, shot] of candidates.entries()) {
    if (edit.shots.some(other => other !== shot && other.source === shot.source)) {
      continue;
    }
    try {
      const crop = await reframe(shot.source, edit.ratio);
      closeups.set(shot, crop);
      const specific = /局部|细节|特写|微距|近景/.test(shot.query);
      const middle = i > 0 && i < candidates.length - 1;
      if (middle && (specific || i % 2 === 1) && !/包装|规格|整罐|标签/.test(shot.query)) {
        Object.assign(shot, { poster: false, motion: i % 2 ? 'push' : 'pull' });
      }
    } catch (error) {
      notify(error.message || '本镜保留原海报');
    }
  }
}
function cropSwitch(shot, index) {
  const toggle = create('button', 'text cropSwitch', shot.poster ? '改用商品特写' : '特写 · 恢复海报');
  toggle.onclick = () => {
    state.shots[index].poster = !shot.poster;
    state.shots[index].motion = shot.poster ? 'hold' : 'push';
    drawShots();
    modified();
  };
  return toggle;
}
function croppedAsset(shot) {
  return !shot.generated && !shot.poster ? closeups.get(shot) : null;
}
function exportAssets() {
  const list = [...state.assets];
  state.shots.forEach(shot => {
    const crop = croppedAsset(shot);
    if (crop) {
      if (state.shots.some(other => other !== shot && other.source === shot.source)) {
        throw new Error('多镜使用同一张图，请先恢复海报或改选其他素材');
      }
      list[shot.source] = crop;
    }
  });
  return list;
}
function showPlacement(kind) {
  studio.placement = kind;
  $('casting').hidden = kind === 'free';
}

function startGuanghe() {
  showPlacement('feed');
  $('autoPlan').checked = state.sample.ai;
  $('visual').checked = true;
  $('ratio').value = '9:16';
  $('seconds').value = '18';
  $('seconds').disabled = false;
  $('timing').value = 'even';
  $('fit').value = 'cover';
  switches.forEach(key => { $(key).checked = true; });
}

function newProject() {
  state.demo = false;
  startGuanghe();
  useLibrary(true);
  drawAssets();
  invalidate();
  preview(null);
}

function refreshCasting() {
  const index = state.assets.indexOf(studio.actor);
  const menu = $('talent');
  menu.replaceChildren(new Option('不指定模特视频', ''));
  state.assets.forEach((item, i) => {
    if (item.video) {
      menu.add(new Option(item.name, i));
    }
  });
  if (index !== -1) {
    menu.value = index;
  } else {
    studio.actor = null;
  }
  $('breakfast').disabled = Boolean(studio.actor?.breakfast);
  $('breakfast').textContent = studio.actor?.breakfast ? '已指定早餐模特' : '加入早餐模特 · 6 秒';
}
async function addBreakfast() {
  if (studio.auto && !studio.picked) {
    await pickFromLibrary($('prompt').value);
  }
  if (state.demo || !state.assets.length) {
    notify('请先导入商品图片或视频，再加入模特');
    return;
  }
  let actor = state.assets.find(asset => asset.breakfast);
  if (!actor) {
    const res = await fetch('/web/breakfast-8295300.mp4');
    if (!res.ok) {
      throw new Error('本机没有早餐样片，请自行导入模特视频');
    }
    const file = new File([await res.blob()], '早餐模特-情景演绎.mp4', { type: 'video/mp4' });
    addFiles([file]);
    actor = state.assets.find(asset => asset.file === file);
    if (!actor) {
      return;
    }
    actor.breakfast = true;
  }
  $('talent').value = String(state.assets.indexOf(actor));
  $('talent').onchange();
}
function openBeanCases() {
  const boards = create('div', 'caseTabs rankClips');
  const traffic = create('button', '', '引流 · 11 秒');
  const sale = create('button', '', '成交 · 18 秒');
  boards.append(traffic, sale);
  const rank = create('div', 'caseTabs rankClips');
  const short = create('button', '', '10 秒 · 早餐换一杯');
  const story = create('button', '', '16 秒 · 猜猜什么豆');
  rank.append(short, story);
  const tabs = create('div', 'caseTabs');
  const video = create('video');
  video.controls = true;
  video.playsInline = true;
  video.className = 'caseVideo';
  const info = create('p', 'muted');
  const save = create('a', 'primary', '保存 MP4');
  const compare = create('button', 'text', '倒豆浆 · 改前改后');
  const clean = create('button', 'text', '无字动效素材');
  const extra = create('div', 'caseTabs');
  extra.append(compare, clean);
  const select = (tab, src, title, note) => {
    for (const item of [...boards.children, ...rank.children, ...tabs.children, ...extra.children]) {
      item.setAttribute('aria-pressed', String(item === tab));
    }
    video.pause();
    video.src = src;
    save.href = video.src;
    save.download = title + '.mp4';
    info.textContent = note;
  };
  video.onerror = () => { info.textContent = '本机未找到案例视频。'; };
  traffic.onclick = () => select(traffic, '/web/bean-rank-traffic.mp4', '引流-黑豆里面什么颜色',
    '引流榜参考 · 木勺抬起，近看黑皮，再揭晓豆芯颜色。人物为早餐情景演绎。');
  sale.onclick = () => select(sale, '/web/bean-rank-sale.mp4', '成交-一罐多少克',
    '成交榜参考 · 从早餐用法讲到绿芯，最后停在净含量 800 克的罐身。人物为情景演绎。');
  short.onclick = () => select(short, '/web/bean-rank-short.mp4', '早餐换一杯-10秒',
    '参考五常大米和芝士碎。固定一句标题，跟着模特倾壶、倒浆、抬勺的动作看食材。');
  story.onclick = () => select(story, '/web/bean-rank-story.mp4', '这杯用的什么豆-16秒',
    '参考蔬菜卷的近景和披萨的人物镜头。先看豆浆，接着揭晓黑皮、绿芯和规格，再回到早餐。');
  for (const kind of ['main', 'feed', 'detail']) {
    const tab = create('button', '', placements[kind][0]);
    tab.onclick = () => select(tab, `/examples/market/${kind}?v=30fps`, placements[kind][0] + '-黑豆',
      placements[kind][3] + ' 人物为早餐场景演绎，豆粒和液流为动画示意。');
    tabs.append(tab);
  }
  compare.onclick = () => select(compare, '/web/bean-compare.mp4', '倒豆浆-改前改后',
    '左侧初版，右侧新版。观察模特动作、液柱、杯面波纹和字幕进出。');
  clean.onclick = () => select(clean, '/web/bean-pour.mp4', '豆浆特写-无字素材',
    '6 秒 · 无声 · 由商品图制作的液流动效，可保存后导入剪辑台。');
  dialog('东北黑豆 · 光合榜单参考', boards, video, info, save, rank, tabs, extra);
  $('dialog').addEventListener('close', () => video.pause(), { once: true });
  const view = new URLSearchParams(location.search).get('view');
  const first = new Map([['compare', compare], ['short', short], ['feed', tabs.children[1]],
    ['story', story], ['traffic', traffic], ['sale', sale]]);
  (first.get(view) || sale).click();
}
function initMarket() {
  for (const id of [...fields, ...switches, 'autoPlan', 'visual', 'talent', 'artMode']) {
    $(id).addEventListener('change', () => { studio.customized = true; });
  }
  $('moreTools').onclick = () => {
    const expanded = document.body.classList.toggle('advanced');
    $('moreTools').setAttribute('aria-expanded', String(expanded));
    $('moreTools').replaceChildren(icon('adjustments-horizontal'), expanded ? '收起高级编辑' : '高级编辑');
    planMode();
    document.querySelector('.left').scrollTop = 0;
  };
  $('breakfast').onclick = () => busy(addBreakfast);
  $('talent').onchange = () => {
    studio.actor = $('talent').value === '' ? null : state.assets[Number($('talent').value)];
    if (studio.actor) {
      useLibrary(false);
      $('autoPlan').checked = true;
      drawAssets();
    } else {
      refreshCasting();
    }
    invalidate();
  };
  $('shareCopy').onchange = invalidate;
}
