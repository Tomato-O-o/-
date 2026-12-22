'use strict';

const { checkDraft, selectMovie } = require('./autofill.cjs');
const { candidates } = require('./policy.cjs');

class PendingUpload extends Error {}

// The desktop grants a fill session only for an unrestricted selection.
async function selectionForProduct(product, lookup) {
  const [item] = candidates([{ ...product, id: product.itemId }]);
  const selection = { itemId: product.itemId, name: product.name, imageUrl: item.imageUrl };
  try {
    return { ...selection, matches: await lookup(product) };
  } catch (error) {
    if (!(error instanceof PendingUpload)) {
      throw error;
    }
    return { ...selection, matches: [], localOnly: true, notice: error.message };
  }
}

function qualityScore(info, item) {
  const quality = item?.quality;
  const score = [info.qualityScore, quality?.score, quality?.inspection?.score, item?.qualityScore]
    .find(value => Number.isFinite(value) && value >= 0 && value <= 100);
  if (score !== undefined) {
    return score;
  }
  // Legacy exports have findings but no numeric score. Only rank eligible exports.
  const issues = quality?.inspection?.problems || info.blockers || [];
  const warnings = quality?.warnings || info.warnings || [];
  return Math.max(0, 100 - new Set(issues).size * 5 - new Set(warnings).size);
}

async function matchMovies(origin, product, get = fetch, attempted = new Set()) {
  const signal = AbortSignal.timeout(20000);
  const read = async path => {
    const response = await get(origin + path, { redirect: 'error', signal });
    if (!response.ok) {
      throw new Error('无法核对成片清单，请重新确认商品。');
    }
    return response.json();
  };
  const [rows, history] = await Promise.all([read('/guanghe/list'), read('/history')]);
  const sources = new Map(history.map(item => [item.file.match(/-([a-f0-9]{32})\.mp4$/)?.[1], item]));
  const ready = [];
  const incomplete = [];
  let pending = false;
  for (const row of rows) {
    if (!/^[a-f0-9]{32}$/.test(row.key)) {
      continue;
    }
    const item = sources.get(row.key);
    if (item && (item.platform?.state !== '未送审' || item.platform.firstDecision ||
        item.platform.listing?.videoId)) {
      continue;
    }
    if (row.draft?.itemId !== product.itemId &&
        !item?.sources?.some(source => !source.commonAction && (source.sku === product.itemId ||
          source.sku?.endsWith('-' + product.itemId)))) {
      continue;
    }
    if (attempted.has(row.key)) {
      pending = true;
      continue;
    }
    const info = await read('/guanghe/' + row.key);
    const score = qualityScore(info, item);
    const draft = info.draft;
    const offer = info.fillOffer;
    if (info.status !== '本机初检通过' || info.blockers?.length !== 0 || offer?.preview) {
      continue;
    }
    if (offer?.preview === false && offer.itemId === product.itemId && offer.name === product.name &&
        (!draft || draft.declaration === '待确认')) {
      ready.push({ key: row.key, score, stamp: row.stamp, goal: info.goal, fingerprint: info.fingerprint,
        title: offer.title, cover: draft?.cover || '中间', form: { ...offer, fingerprint: info.fingerprint } });
      continue;
    }
    if (info.groups?.length !== 1 || info.blockers?.length !== 0 ||
        info.status !== '本机初检通过' || (draft && draft.itemId !== product.itemId)) {
      continue;
    }
    const group = info.groups[0];
    const verified = group && draft?.verifiedGroup === group && draft.fingerprint === info.fingerprint &&
      draft.checked === true && !/^[1-9]\d{8,18}$/.test(group);
    if (group !== product.itemId && !group?.endsWith('-' + product.itemId) && !verified) {
      continue;
    }
    const candidate = { score, fingerprint: info.fingerprint, key: row.key, stamp: row.stamp, goal: info.goal || row.goal,
      title: draft?.title || '', cover: draft?.cover || '中间', draft };
    try {
      checkDraft(info, product, { shop: draft?.shop, revision: draft?.revision });
      ready.push(candidate);
    } catch (error) {
      candidate.issue = info.issues?.[0] || error.message;
      incomplete.push(candidate);
    }
  }
  // Keep incomplete versions out of one-click upload, but let the operator finish a missing draft.
  if (!ready.length && pending) {
    throw new PendingUpload('该商品已有上传记录，发布结果待核对。本次仅在本机试剪，不会重复上传。');
  }
  return ready.length ? ready.sort((a, b) => b.score - a.score ||
    (b.stamp || '').localeCompare(a.stamp || '') || a.key.localeCompare(b.key)) : incomplete;
}

function pickMatch(choice, term, frame, now) {
  if (!choice || choice.token !== term?.token || choice.frame !== frame || choice.expires <= now ||
      !/^[a-f0-9]{32}$/.test(term?.movie)) {
    return null;
  }
  const selected = choice.matches.find(row => row.key === term.movie);
  if (selected?.issue && term.saved && term.saved.revision === (selected.draft?.revision || 0) + 1 &&
      term.saved.fingerprint === selected.fingerprint && typeof term.saved.shop === 'string' &&
      term.saved.shop.trim() && (!selected.draft?.shop || selected.draft.shop === term.saved.shop)) {
    // The upload path re-reads the saved record twice, including its authorization.
    return { shop: term.saved.shop, revision: term.saved.revision, fingerprint: selected.fingerprint };
  }
  if (!selected || selected.form || selected.issue || selectMovie([selected], choice.product, '').movie !== term.movie) {
    return null;
  }
  return { shop: selected.draft.shop, revision: selected.draft.revision };
}

module.exports = { matchMovies, pickMatch, selectionForProduct };
