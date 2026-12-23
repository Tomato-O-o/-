'use strict';

// Only operate on the visible Guanghe publisher. No access to login fields or session data.
function guardForm(trialItem = '', assist = false) {
  if (document.documentElement.hasAttribute('data-jianxu-preview')) {
    return;
  }
  document.documentElement.setAttribute('data-jianxu-preview', '1');
  // Assisted mode never clicks publish. Keep the platform's own disabled state intact.
  let manualSubmit = false;
  const root = document.documentElement;
  const canPublish = () => assist && root.dataset.jxReady && root.dataset.jxReady === root.dataset.jxUpload;
  const publish = /^(立即发布|定时发布|确认发布|提交发布|发布|发布作品|提交审核)$/;
  function lock() {
    for (const button of document.querySelectorAll('button,[role=button],input[type=file]')) {
      if (assist && publish.test(button.innerText?.trim())) {
        continue;
      }
      if (button.type === 'file' || /^(立即发布|定时发布|确认发布|提交发布|发布|发布作品|提交审核|上传视频)$/.test(button.innerText?.trim())) {
        if (!button.disabled) {
          button.disabled = true;
          button.title = '剪序预演模式，手动上传和发布已关闭';
          button.style.opacity = '0.4';
          button.style.pointerEvents = 'none';
        }
      }
    }
  }
  const stop = event => {
    event.preventDefault();
    event.stopImmediatePropagation();
  };
  document.addEventListener('submit', event => {
    if (!manualSubmit || !canPublish() || !event.isTrusted) {
      stop(event);
    }
  }, true);
  document.addEventListener('drop', event => {
    const files = event.dataTransfer?.files;
    const allowedItem = trialItem || (assist && root.dataset.jxUpload);
    if (allowedItem && event.isTrusted === false && files?.length === 1 &&
        root.dataset.jxUpload === allowedItem &&
        files[0].name === 'jianxu-' + allowedItem + '.mp4' && files[0].type === 'video/mp4') {
      return;
    }
    stop(event);
  }, true);
  document.addEventListener('click', event => {
    const button = event.target.closest('button,[role=button],input[type=file],label');
    if (assist && !button && publish.test(event.target.innerText?.trim()) && (!canPublish() || !event.isTrusted)) {
      stop(event);
      return;
    }
    if (assist && button && publish.test(button.innerText.trim())) {
      if (!canPublish() || !event.isTrusted) {
        stop(event);
      } else {
        manualSubmit = true;
        setTimeout(() => { manualSubmit = false; }, 0);
      }
      return;
    }
    if (button && (button.type === 'file' ||
        /^(立即发布|定时发布|确认发布|提交发布|发布|发布作品|提交审核|上传视频)$/.test(button.innerText.trim()))) {
      stop(event);
    }
  }, true);
  lock();
  new MutationObserver(lock).observe(document.documentElement, {
    childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'],
  });
}

async function readShop(command, term, allowCounter = false, requireEmpty = false) {
  const visible = element => Boolean(element?.getClientRects().length);
  const boxes = () => [...document.querySelectorAll('input[role="searchbox"]')].filter(input =>
    input.placeholder === '输入商品关键词或商品ID' && visible(input));
  let quota = '';
  // Once a product is linked Guanghe replaces the text button with a + and a quota, e.g. 1/6.
  // Only click a unique quota inside the association section. Never click a thumbnail or checkbox.
  if (!boxes().length) {
    const nodes = [...document.querySelectorAll('div,span,a,button,label,p,strong,i')];
    const compact = node => (node.innerText || '').replace(/\s/g, '');
    const dialogSelector = '[role=dialog],.next-dialog';
    if ([...document.querySelectorAll(dialogSelector)].some(visible)) {
      return { error: '请先切换到“关联商品”窗口的“本店商品”页。' };
    }
    const labels = nodes.filter(node => ['关联商品', '*关联商品'].includes(compact(node)) && visible(node));
    const buttons = nodes.filter(node => compact(node) === '添加商品' && !node.children.length && visible(node));
    const quotas = nodes.filter(node => /^[0-6]\/6$/.test(compact(node)) && visible(node) &&
      ![...node.children].some(child => compact(child) === compact(node)) &&
      !node.closest('a,button,input,label,[role=checkbox],[role=button][aria-disabled=true]') &&
      !node.querySelector('img,input,button,a'));
    if (!buttons.length && quotas.length === 1 && labels.length) {
      const counter = quotas[0];
      let section = counter.parentElement;
      for (let level = 0; level < 7 && section && section !== document.body; level += 1) {
        if (labels.some(label => section.contains(label))) {
          if (!/发布设置|上传视频|立即发布|创作者声明/.test(compact(section))) {
            const count = Number(compact(counter)[0]);
            if (count === 6 || (!allowCounter && command === 'search') || (requireEmpty && count > 0)) {
              return { error: '右侧已有商品，请先核对“关联商品”中的已选商品。' };
            }
            quota = compact(counter);
            buttons.push(counter);
          }
          break;
        }
        section = section.parentElement;
      }
    }
    if (buttons.length !== 1) {
      return { error: '请点右侧“关联商品”的＋号或“添加商品”，在“本店商品”中重新读取。' };
    }
    buttons[0].click();
  }
  const pause = () => new Promise(resolve => setTimeout(resolve, 120));
  for (let i = 0; i < 25 && !boxes().length; i += 1) {
    await pause();
  }
  const input = boxes()[0];
  const modal = input?.closest('[role=dialog],.next-dialog');
  if (!modal || !modal.innerText.includes('本店商品')) {
    return { error: (quota ? '光合关联栏显示 ' + quota + '。' : '') +
      '未找到“本店商品”窗口，请点右侧“关联商品”旁的＋号，再读取。' };
  }
  const selected = modal.querySelector('[role=tab][aria-selected=true]');
  if (selected && selected.innerText.trim() !== '本店商品') {
    return { error: '请先切回本店商品。' };
  }
  if (command === 'picker') {
    return { list: [], picked: [], quota };
  }
  if (command === 'search') {
    const button = modal.querySelector('[role=button][aria-label="搜索"]');
    if (!button) {
      return { error: '请在右侧按商品 ID 或关键词搜索，再读取当前列表。' };
    }
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, term);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await pause();
    if (input.value !== term || !visible(button)) {
      return { error: '搜索框未更新，请在右侧手动查询。' };
    }
    button.click();
  }
  function extract() {
    const list = [];
    const picked = [];
    const checked = 'input[type=checkbox]:checked,[role=checkbox][aria-checked=true]';
    for (const anchor of modal.querySelectorAll('a[href]')) {
      if (!URL.canParse(anchor.href)) {
        continue;
      }
      const url = new URL(anchor.href);
      if (visible(anchor) && ['item.taobao.com', 'detail.tmall.com'].includes(url.hostname) &&
          !url.port && !url.username && !url.password && url.pathname === '/item.htm' && url.protocol === 'https:') {
        const item = { id: url.searchParams.get('id'), name: anchor.innerText.trim() };
        if (!/^[1-9]\d{0,18}$/.test(item.id || '') || !item.name) {
          continue;
        }
        list.push(item);
        if (command === 'selected' || command === 'read' || command === 'search') {
          let row = anchor.parentElement;
          while (row && row !== modal) {
            const links = [...row.querySelectorAll('a[href]')].filter(visible);
            if (links.some(link => link.href !== anchor.href)) {
              break;
            }
            const inputs = row.querySelectorAll('input[type=checkbox]');
            const checks = inputs.length ? inputs : row.querySelectorAll('[role=checkbox]');
            if (checks.length) {
              const photos = [...row.querySelectorAll('img')].filter(node => node.src && visible(node));
              if (checks.length === 1 && photos.length === 1 && photos[0].src) {
                item.imageUrl = photos[0].src.split(/[?#]/)[0];
              }
              if (command !== 'search' && checks.length === 1 && checks[0].matches(checked)) {
                picked.push(item);
              }
              break;
            }
            row = row.parentElement;
          }
        }
      }
    }
    return { list, picked };
  }
  for (let i = 0; i < 32; i += 1) {
    await pause();
    if (!visible(input) || (command === 'search' && input.value !== term)) {
      return { error: '商品搜索已变化，请重新读取。' };
    }
    const activeTab = modal.querySelector('[role=tab][aria-selected=true]');
    if (activeTab && activeTab.innerText.trim() !== '本店商品') {
      return { error: '商品页签已切换，请重新读取本店商品。' };
    }
    const { list, picked } = extract();
    if (command === 'read' && list.length) {
      return { list, picked, quota };
    }
    if (command === 'selected') {
      if (picked.length) {
        return { list: picked, picked, quota };
      }
      continue;
    }
    if (command === 'search') {
      const exact = list.filter(row => /^\d+$/.test(term) ? row.id === term : row.name.includes(term));
      if (exact.length) {
        return { list: exact };
      }
    }
    if (modal.innerText.includes('没有找到') && (!term || modal.innerText.includes(term))) {
      return { error: '本店未找到该商品，请核实商品 ID 或调整关键词。' };
    }
  }
  if (command === 'selected') {
    return { error: (quota ? '光合关联栏显示 ' + quota + '。' : '') +
      '当前页没有可核实的勾选项。请点右侧“已选商品”核对，或按商品 ID 查本店后再读取已选。' };
  }
  return { error: '未确认到精确匹配。请核对右侧商品列表，再读取当前页。' };
}

// Runs in the publisher frame. Return flags only, never the contents of a draft.
function inspectForm() {
  const visible = node => node.getClientRects().length > 0;
  const nodes = selector => [...document.querySelectorAll(selector)];
  const body = (document.body?.innerText || '').replace(/\s/g, '');
  const editing = nodes('input:not([type]),input[type=text],textarea,[contenteditable=true]')
    .some(node => visible(node) && (node.value || node.innerText || '').trim());
  const media = nodes('input[type=file]').some(node => node.files?.length) ||
    nodes('video').some(node => visible(node) && (node.src || node.currentSrc || node.poster)) ||
    Boolean(document.documentElement.dataset.jxUpload);
  const modal = nodes('[role=dialog],.next-dialog').some(visible);
  const counts = nodes('span,div,p,i').filter(node => visible(node) &&
    /^[0-6]\/6$/.test((node.innerText || '').replace(/\s/g, '')));
  const occupied = counts.some(node => !node.innerText.trim().startsWith('0'));
  const ready = body.includes('关联商品') && (counts.length > 0 || body.includes('添加商品'));
  return { ready: ready && !modal, occupied, dirty: Boolean(editing || media || /上传中|上传成功|重新上传/.test(body)) };
}

module.exports = { guardForm, readShop, inspectForm };
