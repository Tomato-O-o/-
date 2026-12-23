'use strict';

// This is a review filter only. It never grants a binding, a licence or editing eligibility.
export const queues = ['全部', '需人工看', 'AI 已识别', '等待识别', '已处理'];
const machineSources = new Set([
  '双视觉模型', '多帧画面识别', 'Astra 高置信度', '画面识别', 'OCR', '口播', 'OCR+口播',
]);
const unresolved = new Set(['缺品名', '仅相关', '需重审', '编号未命中', '编号冲突', '待补证', '候选不符']);

export function classify(item) {
  const { state, last, process, productMatch } = item;
  let status = state;
  if (last?.actorType === 'AI') {
    if (state === '人工绑定') {
      status = 'AI 复核绑定';
    } else if (state === '暂缓') {
      status = last.evidence?.verdict || '待补证';
    }
  }
  const manual = reason => ({ group: '需人工看', status, reason });
  if (state === '原件异常' || item.conflict || state === '编号冲突' || state === '需重审') {
    return manual(item.reason);
  }
  if (item.video && process?.indexState === 'failed') {
    return { group: '需人工看', status: '识别失败', reason: '后台识别失败，请检查原片或重试识别。' };
  }
  if (item.bound || status === '暂缓' || status === '已解除') {
    return { group: '已处理', status, reason: item.reason };
  }
  if (item.video && ['queued', 'processing'].includes(process?.indexState)) {
    const running = process.indexState === 'processing';
    return {
      group: '等待识别', status: running ? '识别中' : '排队中',
      reason: running ? '正在分析画面与声音，完成后自动分组。' : '还未轮到这条原片，无需人工补品名。',
    };
  }
  if (item.video && process?.indexState !== 'ready') {
    return { group: '需人工看', status: '状态待核', reason: '没有可核实的识别进度，请重新匹配。' };
  }
  if (productMatch?.tier === '冲突排除') {
    status = '商品冲突';
    return manual(productMatch.reason || '存在商品冲突，需要核对原片。');
  }
  if (status === '缺品名' && typeof process?.hasText === 'boolean') {
    status = process.hasText ? '有文字待核品名' : '看画面核品名';
    return manual(process.hasText
      ? '已提取口播或画面文字，主商品还不明确。可点击线索核对包装和实物。'
      : '未提取到可读文字，请查看镜头里的包装和实物。');
  }
  if (unresolved.has(status)) {
    return manual(item.reason);
  }
  const name = item.canonical_product;
  if (name && name !== '待确认' && item.labels?.includes(name)
    && machineSources.has(item.canonical_source)) {
    return { group: 'AI 已识别', status, reason: item.reason };
  }
  return manual('缺少明确的主体证据，请核对画面和包装。');
}

export function currentProgress(previous, next) {
  if (!previous || previous.id !== next.id) {
    return false;
  }
  if (!previous.last) {
    return true;
  }
  return Number.isInteger(next.last?.seq) && next.last.seq >= previous.last.seq;
}

export function splitClips(segments) {
  const groups = { 待看: [], 有标签: [] };
  for (const clip of segments) {
    if (!Number.isFinite(clip.start) || clip.start < 0
      || !Number.isFinite(clip.end) || clip.end <= clip.start) {
      continue;
    }
    const objects = clip.objects || [];
    const actions = clip.actions || [];
    const labels = [...new Set([...objects, ...actions])].join('、');
    const needsReview = !objects.length || clip.uncertain;
    const prefix = (clip.manual || clip.checked) ? '已核对' : '画面';
    const group = needsReview ? '待看' : '有标签';
    const note = objects.length ? '画面存疑' : '物体未明确';
    groups[group].push({
      start: clip.start, end: clip.end,
      text: [needsReview ? note : prefix, labels].filter(Boolean).join(' · '),
    });
  }
  return groups;
}

// Use the most recent continuous intake, not a reconstructed upload manifest.
export function recentWindow(sorted) {
  let previous;
  const result = [];
  for (const item of sorted) {
    const time = item.process?.addedAt;
    if (!Number.isFinite(time) || time <= 0 || (previous && previous - time > 30 * 60000)) {
      break;
    }
    result.push(item);
    previous = time;
  }
  return result;
}
