'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { createHash } = require('node:crypto');

const worksUrl = 'https://creator.guanghe.taobao.com/page/workspace/tb';
function isWorks(url) {
  if (!URL.canParse(url)) {
    return false;
  }
  const target = new URL(url);
  return !target.username && !target.password && target.origin + target.pathname === worksUrl;
}

// Read table cells only. No account data, page controls or publication actions.
function readWorks() {
  const result = [];
  const visible = node => node.getClientRects().length > 0;
  const rowSelector = 'tr,[role=row],.next-table-row';
  for (const row of document.querySelectorAll(rowSelector)) {
    if (!visible(row)) {
      continue;
    }
    // The first cell can itself contain a two-column layout (duration and title).
    const parts = [...row.querySelectorAll('td,[role=cell],[role=gridcell]')]
      .filter(cell => visible(cell) && cell.closest(rowSelector) === row)
      .map(cell => cell.innerText.trim());
    const index = parts.findIndex(text => /ID\s*[:：]\s*\d{6,19}\s*[|｜]/i.test(text));
    if (index < 0) {
      continue;
    }
    const info = parts[index];
    const match = info.match(/ID\s*[:：]\s*(\d{6,19})\s*[|｜]\s*(\d{4}-\d\d-\d\d\s+\d\d:\d\d:\d\d)/i);
    const status = parts[index + 1] || '';
    const labels = status.match(/公域审核(?:不通过|通过|中)/g);
    if (!match || labels?.length !== 1 || /作品违规/.test(status)) {
      continue;
    }
    const title = info.slice(0, match.index).trim().replace(/^(?:置顶\s*)?\d{1,3}:[0-5]\d\s+/, '')
      .replace(/^置顶\s+/, '').trim();
    const duration = parts.slice(0, index + 1).join('\n').match(/(?:^|\s)(\d{1,3}):([0-5]\d)(?=\s|$)/);
    const links = [...(row.querySelectorAll('a[href]') || [])].filter(link => link.href && URL.canParse(link.href));
    const items = [...new Set(links.map(link => new URL(link.href)).filter(url =>
      ['item.taobao.com', 'detail.tmall.com'].includes(url.hostname) && url.pathname === '/item.htm')
      .map(url => url.searchParams.get('id')).filter(id => /^[1-9]\d{0,18}$/.test(id)))];
    if (items.length > 1) {
      continue;
    }
    result.push({ id: match[1], ...(items.length ? { itemId: items[0] } : {}), title: title.slice(0, 1000), time: match[2].replace(/\s+/, ' '),
      seconds: duration ? Number(duration[1]) * 60 + Number(duration[2]) : null,
      label: labels[0], online: status.match(/已上架|已下架/)?.[0] || '' });
    if (result.length >= 100) {
      break;
    }
  }
  return result;
}

const states = new Map([['公域审核中', '审核中'], ['公域审核通过', '通过'], ['公域审核不通过', '驳回']]);
const keyOf = file => /^成片-\d{8}-\d{6}-([a-f0-9]{32})\.mp4$/.exec(file)?.[1];
const { root } = require('./paths.cjs');
const folder = path.join(root, '.runtime');

async function rememberUpload(movie, draft, digest) {
  const record = { movie, digest, shop: draft.shop, itemId: draft.itemId, title: draft.title.trim(),
    fingerprint: draft.fingerprint, revision: draft.revision, verified: Date.now() };
  await fs.writeFile(path.join(folder, 'work-ready-' + digest + '.json'), JSON.stringify(record), { flag: 'wx' });
}

async function readProof(name, history, drafts) {
  const proof = JSON.parse(await fs.readFile(path.join(folder, name), 'utf8'));
  if (name !== 'work-ready-' + proof.digest + '.json' || !/^[a-f0-9]{64}$/.test(proof.digest)) {
    throw new Error('上传记录异常');
  }
  const item = history.find(entry => keyOf(entry.file) === proof.movie);
  const draft = drafts.find(entry => entry.key === proof.movie)?.draft;
  if (!item || item.platform.revision !== 0 || draft?.checked !== true || draft.rights !== true ||
      !draft.verifiedGroup || draft.itemId !== proof.itemId || draft.shop !== proof.shop ||
      draft.title.trim() !== proof.title || draft.revision !== proof.revision ||
      draft.fingerprint !== proof.fingerprint) {
    return null;
  }
  const receipt = JSON.parse(await fs.readFile(path.join(folder, 'guanghe-upload-' + proof.digest + '.json'), 'utf8'));
  const file = path.join(root, 'output', item.file);
  const workflow = JSON.parse(await fs.readFile(file.replace(/\.mp4$/, '.workflow.json'), 'utf8'));
  const start = Date.parse(receipt.time);
  if (receipt.itemId !== proof.itemId || receipt.movie !== proof.movie || receipt.digest !== proof.digest ||
      !Number.isFinite(start) || !(proof.verified >= start) || !(Number(workflow.actualSeconds) > 0)) {
    throw new Error('请核对上传凭据');
  }
  return { item, draft, start, seconds: Number(workflow.actualSeconds), digest: proof.digest };
}

function sameUpload(work, choice) {
  const time = Date.parse(work.time.replace(' ', 'T') + '+08:00');
  const normalize = value => (value || '').replace(/[\s\u200b\ufeff]+/g, ' ').trim();
  const text = normalize(work.title);
  // Guanghe may display the description, including hashtags, in the title column.
  const copyMatches = text && [choice.draft.title, choice.draft.description].some(value => normalize(value) === text);
  return (!work.itemId || work.itemId === choice.draft.itemId) && copyMatches && time >= choice.start - 1000 &&
    time <= choice.start + 3600000 && work.seconds > 0 && Math.abs(work.seconds - choice.seconds) < 1;
}

function changesFor(rows, history, choices) {
  const changes = [];
  let matched = 0;
  let ambiguous = 0;
  for (const row of rows) {
    if (typeof row?.id !== 'string' || !/^[1-9]\d{5,18}$/.test(row.id) || !states.has(row.label) ||
        typeof row.title !== 'string' || !row.title || typeof row.time !== 'string' ||
        !/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(row.time)) {
      continue;
    }
    const bound = history.filter(movie => movie.platform?.listing?.videoId === row.id);
    if ((bound.length && row.itemId && bound[0].platform.listing.itemId !== row.itemId) ||
        bound.length > 1 || rows.filter(other => other.id === row.id).length !== 1) {
      ambiguous += 1;
      continue;
    }
    let item = bound[0];
    let proof;
    let listing = item?.platform.listing;
    if (!item) {
      const candidates = choices.filter(entry => sameUpload(row, entry));
      if (!candidates.length) {
        continue;
      }
      if (candidates.length !== 1 || rows.filter(other => sameUpload(other, candidates[0])).length !== 1) {
        ambiguous += 1;
        continue;
      }
      proof = candidates[0];
      item = proof.item;
      const { shop, itemId, name } = proof.draft;
      listing = { shop, itemId, name, videoId: row.id, status: '待核对' };
    }
    const previous = item.platform;
    const state = states.get(row.label);
    const key = keyOf(item.file);
    if (!key || previous.revision < 0 || (state === '审核中' && ['通过', '驳回'].includes(previous.state))) {
      ambiguous += 1;
      continue;
    }
    // Audit decisions and availability are separate facts.
    let status = listing.status;
    if (row.online === '已下架' || (state === '通过' && row.online === '已上架')) {
      status = row.online;
    } else if (state !== '通过' && status === '已上架') {
      status = '待核对';
    }
    matched += 1;
    if (bound.length && previous.state === state && status === listing.status) {
      continue;
    }
    const reason = state === '驳回' ? previous.reason || '公域审核不通过，具体原因请查看光合作品详情' : '';
    changes.push({ key, proof, data: { state, reason, revision: previous.revision, listing: { ...listing, status } } });
  }
  return { matched, ambiguous, changes };
}

async function syncWorks(origin, rows, current, get = fetch) {
  if (!Array.isArray(rows) || rows.length > 100 || !current()) {
    throw new Error('作品页已变化');
  }
  const request = async (suffix, data) => {
    const options = { redirect: 'error', signal: AbortSignal.timeout(10000) };
    if (data) {
      options.method = 'POST';
      options.headers = { 'Content-Type': 'application/json', 'X-Local-Edit': '1' };
      options.body = JSON.stringify(data);
    }
    const response = await get(origin + suffix, options);
    if (!response.ok) {
      throw new Error('本机记录已变化或服务不可用');
    }
    return response.json();
  };
  const [history, drafts] = await Promise.all([request('/history'), request('/guanghe/list')]);
  const choices = [];
  let failed = 0;
  await fs.mkdir(folder, { recursive: true });
  for (const name of (await fs.readdir(folder)).filter(value => /^work-ready-[a-f0-9]{64}\.json$/.test(value))) {
    try {
      const choice = await readProof(name, history, drafts);
      if (choice) {
        choices.push(choice);
      }
    } catch {
      failed += 1;
    }
  }
  const plan = changesFor(rows, history, choices);
  let saved = 0;
  for (const { key, proof, data } of plan.changes) {
    try {
      if (proof) {
        const detail = await request('/guanghe/' + key);
        const bytes = await fs.readFile(path.join(root, 'output', proof.item.file));
        if (detail.fingerprint !== proof.draft.fingerprint || detail.draft?.revision !== proof.draft.revision ||
            detail.draft?.itemId !== proof.draft.itemId || detail.draft?.shop !== proof.draft.shop ||
            createHash('sha256').update(bytes).digest('hex') !== proof.digest) {
          failed += 1;
          continue;
        }
      }
      if (!current()) {
        throw new Error('作品页已切换');
      }
      await request('/history/' + key + '/review', data);
      saved += 1;
    } catch {
      failed += 1;
    }
  }
  const missing = new Set();
  for (const { platform } of history) {
    const id = platform?.listing?.videoId;
    if (platform?.state === '审核中' && typeof id === 'string' && /^[1-9]\d{5,18}$/.test(id) &&
        !rows.some(row => row.id === id)) {
      missing.add(id);
    }
  }
  // Pinned works can fill page one. Search recent unbound uploads by product keyword.
  const keywords = new Set();
  for (const choice of choices) {
    if (Date.now() - choice.start > 3600000 || rows.some(row => sameUpload(row, choice))) {
      continue;
    }
    const topic = choice.draft.description?.match(/#([\p{L}\d]{2,20})/u)?.[1];
    const keyword = topic || choice.draft.title.trim().match(/^[\p{L}\d]{2,16}/u)?.[0];
    if (keyword && !/^\d+$/.test(keyword)) {
      keywords.add(keyword);
    }
  }
  return { saved, failed, matched: plan.matched, ambiguous: plan.ambiguous,
    missing: [...missing], keywords: [...keywords] };
}

module.exports = { worksUrl, isWorks, readWorks, changesFor, syncWorks, rememberUpload };
