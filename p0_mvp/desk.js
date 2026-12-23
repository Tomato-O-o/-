'use strict';

const host = document.getElementById('shotsPage');
const root = host?.shadowRoot || document;
const base = host ? host.dataset.base.slice(0, -1) : '.';
const get = id => root.getElementById(id);
const form = get('filters');
const editor = get('edit');
const movie = get('movie');
let selected = null;
let offset = 0;
let requestId = 0;
let saving = false;

function node(tag, text) {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

async function api(path, body) {
  const options = body ? {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-JX': '1', 'X-Local-Edit': '1' },
    body: JSON.stringify(body),
  } : {};
  const response = await fetch(base + path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === 'string' ? error.detail : '请求失败，请检查筛选条件和服务状态');
  }
  return response.json();
}

async function status() {
  try {
    const data = await api('/status');
    const done = (data.counts.成功 || 0) + (data.counts.不适用 || 0);
    get('progress').textContent = '原片处理 ' + done + ' / ' + data.total;
    const stats = { 候选片段: data.events, 独立可剪候选: data.usable, 疑似重复组: data.groups, 已修正: data.edits };
    get('stats').replaceChildren(...Object.entries(stats).map(([key, count]) => {
      const box = node('span', key);
      box.append(node('b', count));
      return box;
    }));
    get('status').textContent = Object.entries(data.counts).map(([key, count]) => key + ' ' + count).join('　') +
      '　' + data.errors.map(item => item.key + ' ' + item.reason).join('　');
  } catch (error) {
    get('progress').textContent = error.message;
  }
}

const seconds = value => (value / 1000).toFixed(3);
const span = bounds => bounds.map(seconds).join(' – ') + ' 秒';

function preview(item, row) {
  if (saving) return;
  selected = item;
  get('msg').textContent = '';
  root.querySelectorAll('.active').forEach(el => el.classList.remove('active'));
  row.classList.add('active');
  get('detail').hidden = false;
  get('empty').hidden = true;
  movie.pause();
  movie.src = base + '/play/' + item.k + '#t=' + item.play.map(seconds).join(',');
  get('filename').textContent = item.name;
  get('span').textContent = span(item.play);
  const facts = [
    ['物理镜头序号', item.physical.map(index => index + 1).join('、')],
    ['匹配分数', item.visual === null ? '按结构字段筛选' :
      '画面 ' + item.visual.toFixed(3) + '　语义 ' + item.semantic.toFixed(3)],
    ['来源', item.source + '　原片分类 ' + item.category + '　' + item.k.slice(0, 8)],
    ['历史标签', [...item.rawObjects, ...item.rawActions].join('、') || '无'],
    ['状态推测', item.before + ' → ' + item.after + '　' + item.result],
    ['可见卖点线索', item.proof],
    ['可用性', item.independent + '　' + (item.risk.join('、') || '请复核遮挡和水印')],
    ['技术可剪窗口', item.safe.map(span).join('，') || '无'],
    ['画幅适配', item.fit.join('、') || '放大风险'],
    ['登记', item.usage + (item.same ? '　有同款登记' : '　同款未核实')],
    ['字幕', item.ocr || '本段未采到'],
    ['口播估计', item.speech || '暂无'],
    ['近重复', item.grp ? item.grp.slice(0, 8) + ' / ' + item.grp.split('-')[1] +
      (item.conflict ? '　分类冲突，请先核对' : '') : '未分组'],
  ];
  get('facts').replaceChildren(...facts.map(([label, value]) => node('p', label + '　' + value)));
  editor.elements.objects.value = item.objects.join(' ');
  editor.elements.actions.value = item.actions.join(' ');
  editor.elements.complete.checked = item.complete;
  get('detail').parentElement.scrollTop = 0;
}

function makeRow(item) {
  const row = node('button', '');
  row.className = item.conflict ? 'row warn' : 'row';
  const title = node('span', item.objects.join('、') || '主体待确认');
  title.append(node('small', item.name));
  title.title = item.name;
  const times = node('span', span(item.play));
  times.append(node('small', item.source + '　' + (item.fit.join(' ') || '放大风险')));
  const tag = node('span', '');
  tag.append(node('b', item.actions.join('、') || '动作待确认'));
  tag.append(node('small', item.conflict ? '重复组分类冲突' : (item.usable ? '独立可剪候选' : '待回看')));
  row.append(title, times, tag);
  row.addEventListener('click', () => preview(item, row));
  return row;
}

async function find(page = 0) {
  if (saving) return;
  const ticket = ++requestId;
  const data = Object.fromEntries(new FormData(form));
  data.only = form.elements.only.checked;
  data.duplicate = form.elements.duplicate.checked;
  data.low = Math.round(Number(data.low || 0) * 1000);
  data.high = Math.round(Number(data.high || 600) * 1000);
  data.offset = page;
  get('summary').textContent = '检索中…';
  get('back').disabled = true;
  get('next').disabled = true;
  get('list').replaceChildren();
  selected = null;
  movie.pause();
  movie.removeAttribute('src');
  movie.load();
  get('detail').hidden = true;
  get('empty').hidden = false;
  get('msg').textContent = '';
  try {
    const results = await api('/search', data);
    if (ticket !== requestId) return;
    offset = page;
    get('summary').textContent = results.count ? results.count + ' 段　 第 ' + (page / 24 + 1) + ' 页' : '没有符合条件的镜头，请检查主体或时长';
    get('list').replaceChildren(...results.items.map(makeRow));
    get('back').disabled = page === 0;
    get('next').disabled = page + 24 >= results.count;
  } catch (error) {
    if (ticket === requestId) get('summary').textContent = error.message;
  }
}

editor.addEventListener('submit', async event => {
  event.preventDefault();
  if (!selected || saving) return;
  saving = true;
  const item = selected;
  const button = editor.querySelector('button');
  button.disabled = true;
  try {
    await api('/edit', {
      id: item.id, revision: item.rev, objects: editor.elements.objects.value,
      actions: editor.elements.actions.value, complete: editor.elements.complete.checked,
    });
    saving = false;
    await find();
    get('msg').textContent = '已更新本机镜头库标签和文本向量，保留原始标签。';
    await status();
  } catch (error) {
    get('msg').textContent = error.message + '。若连接中断，请重查后再操作。';
  } finally {
    saving = false;
    button.disabled = false;
  }
});
function enforceEnd() {
  if (!selected || movie.paused) return;
  const end = selected.play[1] / 1000;
  if (movie.currentTime >= end) {
    movie.pause();
    if (movie.currentTime > end + 0.02) movie.currentTime = end;
  } else {
    requestAnimationFrame(enforceEnd);
  }
}
movie.addEventListener('playing', enforceEnd);
movie.addEventListener('error', () => {
  if (selected) get('msg').textContent = '原片不可播放，请检查权限和文件状态。';
});
get('replay').addEventListener('click', () => {
  if (!selected) return;
  movie.currentTime = selected.play[0] / 1000;
  movie.play().catch(() => { get('msg').textContent = '播放失败，请重试'; });
});
get('back').addEventListener('click', () => find(Math.max(0, offset - 24)));
get('next').addEventListener('click', () => find(offset + 24));
form.addEventListener('submit', event => { event.preventDefault(); find(); });
form.addEventListener('reset', () => setTimeout(() => find(), 0));
let timer;
let polling = false;
async function poll() {
  clearTimeout(timer);
  if (polling || host?.hidden) {
    return;
  }
  polling = true;
  await status();
  polling = false;
  if (!host?.hidden) {
    timer = setTimeout(poll, 10000);
  }
}
if (host) {
  root.querySelector('header span').textContent = '镜头检索';
  host.addEventListener('panelshow', poll);
  host.addEventListener('panelhide', () => clearTimeout(timer));
  const more = node('details', '');
  const label = node('summary', '更多筛选');
  const fields = root.querySelector('.fields');
  fields.before(more);
  more.append(label, fields);
  const countFilters = () => {
    const count = [...fields.querySelectorAll('input, select')].filter(input => input.value).length;
    label.textContent = count ? '更多筛选（已设 ' + count + ' 项）' : '更多筛选';
  };
  more.addEventListener('input', countFilters);
  form.addEventListener('reset', () => setTimeout(countFilters, 0));
  form.addEventListener('invalid', () => { more.open = true; }, true);
}
poll();
find();
