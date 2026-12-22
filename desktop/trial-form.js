async (step, fields, bytes) => {
  'use strict';

  const { itemId, product, title, description } = fields;
  const root = document.documentElement;
  const all = (selector, parent = document) => [...parent.querySelectorAll(selector)];
  const visible = node => Boolean(node?.getClientRects().length);
  const clean = text => (text || '').replace(/[\u200b\ufeff]/g, '').trim();
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
  const until = async (test, count = 35) => {
    for (let i = 0; i < count; i += 1) {
      if (test()) {
        return true;
      }
      await pause(200);
    }
    return false;
  };
  const fail = error => ({ error });
  const publishButtons = () => all('button,[role=button],div,a,span').filter(el =>
    visible(el) && el.childElementCount < 2 && clean(el.innerText) === '立即发布');
  const protectedPage = () => {
    if (!root.hasAttribute('data-jianxu-preview')) {
      return false;
    }
    const buttons = publishButtons();
    if (fields.image) {
      return buttons.length > 0 && !root.dataset.jxReady;
    }
    for (const button of buttons) {
      if (!button.inert) {
        button.inert = true;
        button.setAttribute('aria-disabled', 'true');
        button.style.opacity = '0.4';
        button.style.pointerEvents = 'none';
        button.title = '单条联测禁止发布';
      }
    }
    return buttons.length > 0 && buttons.every(button => button.inert);
  };
  const dialog = () => all('[role=dialog],.next-dialog').find(el =>
    visible(el) && el.innerText.includes('本店商品'));
  const productLink = el => {
    if (!URL.canParse(el.href)) {
      return false;
    }
    const url = new URL(el.href);
    return ['https://item.taobao.com', 'https://detail.tmall.com'].includes(url.origin) &&
      url.pathname === '/item.htm' && url.searchParams.get('id') === itemId;
  };
  const imageKey = el => el.src.match(/\/([^/]+?\.(?:jpg|jpeg|png|webp))(?:_|\?|$)/i)?.[1];
  const linked = () => {
    if (fields.image) {
      const quota = all('span,div,p,i').filter(node => visible(node) &&
        clean(node.innerText).replace(/\s/g, '') === '1/6' &&
        ![...node.children].some(child => clean(child.innerText).replace(/\s/g, '') === '1/6'));
      if (dialog() || quota.length !== 1) {
        return false;
      }
      let section = quota[0].parentElement;
      while (section && section !== document.body) {
        if (section.innerText.includes('关联商品')) {
          return !/发布设置|立即发布|上传视频/.test(section.innerText) &&
            all('img', section).filter(el => visible(el) && imageKey(el) === fields.image).length === 1;
        }
        section = section.parentElement;
      }
      return false;
    }
    return !dialog() && root.dataset.jxItem === itemId &&
    (all('a[href]').some(el => visible(el) && productLink(el)) ||
      document.body.innerText.includes(product) || (root.dataset.jxThumb &&
        all('img').some(el => visible(el) && imageKey(el) === root.dataset.jxThumb)));
  };
  const unique = nodes => nodes.length === 1 ? nodes[0] : null;
  const heading = () => unique(all('input,textarea').filter(el =>
    visible(el) && el.placeholder?.includes('加个标题') && !el.disabled && !el.readOnly));
  const editor = () => unique(all('[contenteditable=true],textarea').filter(el =>
    visible(el) && el !== heading() && !el.disabled && !el.readOnly));
  // Guanghe can clear its textarea after consuming input. The rendered editor
  // and its own character counter then carry the committed text.
  const renderedBody = field => {
    if (!(field instanceof HTMLTextAreaElement)) {
      return null;
    }
    const input = heading();
    const hasToolbar = node => {
      const text = node.innerText || '';
      return text.includes('品牌标签') && text.includes('内容标签') && /\d+\s*\/\s*1000(?!\d)/.test(text);
    };
    // The hidden typing surface can be a sibling outside the displayed editor.
    // Find the single description area in the same form as the title.
    let group = input?.parentElement;
    while (group && group !== document.body && !hasToolbar(group)) {
      group = group.parentElement;
    }
    if (!group || group === document.body) {
      return null;
    }
    const box = unique(all('div,section', group).filter(node => visible(node) &&
      !node.contains(input) && hasToolbar(node) &&
      ![...node.children].some(child => visible(child) && hasToolbar(child))));
    if (!box) {
      return null;
    }
    const counts = [...box.innerText.matchAll(/(\d+)\s*\/\s*1000(?!\d)/g)];
    if (counts.length !== 1) {
      return null;
    }
    const length = Number(counts[0][1]);
    let area = box;
    while (area.parentElement && !area.parentElement.contains(input) &&
        !area.parentElement.querySelector('video')) {
      area = area.parentElement;
    }
    const matches = all('div,span,p', area).filter(node => visible(node) && !node.contains(field) &&
      clean(node.innerText) === description &&
      ![...node.children].some(child => clean(child.innerText) === description));
    return { length, exact: matches.length === 1 && length === description.length };
  };
  const bodyText = el => clean(el?.isContentEditable ? el.innerText : el?.value);
  const hasBody = el => Boolean(bodyText(el) || renderedBody(el)?.length);
  const matchesBody = el => {
    const text = bodyText(el);
    if (text) {
      return text === description;
    }
    return renderedBody(el)?.exact === true;
  };
  const video = () => all('video').some(el => el.currentSrc || el.src || el.readyState > 0);
  const failed = () => /上传失败|格式不支持|上传出错|上传异常|转码失败/.test(document.body.innerText);
  const uploaded = () => !failed() && !/上传中|正在上传/.test(document.body.innerText) &&
    (video() || /重新上传|更换视频|上传成功|删除视频/.test(document.body.innerText));
  const inputs = () => all('input[type=file]').filter(el => /video|mp4/i.test(el.accept));
  const fileInput = () => {
    const matching = inputs();
    if (matching.length === 1) {
      return matching[0];
    }
    const any = all('input[type=file]');
    return any.length === 1 && !any[0].accept ? any[0] : null;
  };
  const dropZone = () => {
    const zones = all('div,span,p').filter(el => visible(el) && !el.children.length &&
      /点击上传视频.*拖放到此处/.test(clean(el.innerText)));
    return zones.length === 1 ? zones[0] : null;
  };
  const report = () => '标题' + Number(Boolean(heading())) + '，正文' + Number(Boolean(editor())) +
    '，视频框' + inputs().length + '/' + all('input[type=file]').length;
  // Some publisher transitions reuse the document. Discard old markers only on a
  // positively linked, empty new form. Never overwrite a previous video or text.
  if (step === 'ready' && fields.image && root.dataset.jxUpload && root.dataset.jxUpload !== itemId &&
      linked() && !uploaded() && !video() && !failed() && !/上传中|正在上传/.test(document.body.innerText) &&
      !fileInput()?.files.length && heading() && !clean(heading().value) && editor() && !hasBody(editor())) {
    delete root.dataset.jxReady;
    delete root.dataset.jxUpload;
    delete root.dataset.jxMovie;
  }
  if (!protectedPage()) {
    return fail('未确认立即发布按钮已禁用，已停止。');
  }
  if (step === 'check') {
    if (!heading() || !editor()) {
      return fail('发布表单未就绪，' + report());
    }
    if (!uploaded() && (clean(heading().value) || hasBody(editor()))) {
      return fail('表单里已有文案，未覆盖。');
    }
    if (!uploaded() && !fileInput() && !dropZone()) {
      return fail('未找到唯一的视频输入框，' + report());
    }
    return { ok: true, linked: linked(), uploaded: uploaded(), sameUpload: root.dataset.jxUpload === itemId };
  }
  if (step === 'associate') {
    const modal = dialog();
    const search = modal?.querySelector('input[role=searchbox]');
    if (!modal || search?.value !== itemId) {
      return fail('本店搜索条件已改变。');
    }
    const matches = all('a[href]', modal).filter(a => visible(a) && productLink(a) &&
      a.innerText.includes(product));
    if (matches.length !== 1) {
      return fail('商品卡片未唯一命中，请核对。');
    }
    const hit = matches[0];
    let row = hit.parentElement;
    while (row && row !== modal && !row.querySelector('img')) {
      row = row.parentElement;
    }
    if (!row || row === modal || all('a[href]', row).some(a => !productLink(a))) {
      return fail('商品卡片结构变化，未选中其他商品。');
    }
    const checked = () => all('input:checked,[aria-checked=true]', modal);
    if (checked().some(node => !row.contains(node))) {
      return fail('存在其他已选商品，未更改。');
    }
    const cardImage = row.querySelector('img');
    const checkbox = row.querySelector('input[type=checkbox],[role=checkbox]');
    const chosen = () => checked().some(node => row.contains(node)) ||
      all('img', modal).some(el => visible(el) && !row.contains(el) &&
        (el.src === cardImage.src || (imageKey(el) && imageKey(el) === imageKey(cardImage)))) ||
      all('a[href]', modal).some(el => visible(el) && !row.contains(el) && productLink(el));
    if (!chosen()) {
      if (!checkbox && cardImage.closest('a')) {
        return fail('未识别商品勾选框，已停止。');
      }
      (checkbox || cardImage).click();
    }
    if (!await until(chosen, 12)) {
      return fail('未识别选中标记，请检查商品卡片。' + (checkbox ? '有勾选框' : '图卡'));
    }
    const confirm = all('button,[role=button]', modal).filter(el =>
      visible(el) && clean(el.innerText) === '确定' && !el.disabled);
    if (confirm.length !== 1 || !visible(hit) || search.value !== itemId || !productLink(hit) ||
        !protectedPage() || !chosen()) {
      return fail('未确认唯一选品按钮或商品已变化。');
    }
    root.dataset.jxThumb = imageKey(cardImage) || '';
    confirm[0].click();
    if (!await until(() => !dialog())) {
      return fail('未确认选品弹窗关闭，请查看光合提示。');
    }
    root.dataset.jxItem = itemId;
    if (!await until(linked, 15)) {
      return fail('未能从光合回读关联商品，暂未上传。');
    }
    return { ok: true };
  }
  if (!linked()) {
    return fail('未核对到该商品，请检查关联商品区域。');
  }
  // Same live form only. A second confirmation must never dispatch another file.
  const recheck = step === 'ready' && fields.image && root.dataset.jxUpload === itemId;
  if (recheck && root.dataset.jxMovie !== fields.movieKey) {
    return fail('本页已上传其他版本，请核对原成片，禁止重传。');
  }
  if (!recheck && (step === 'ready' || step === 'upload')) {
    const input = fileInput();
    const zone = input ? null : dropZone();
    if (uploaded() || root.dataset.jxUpload || (!input && !zone) || input?.files.length ||
        !heading() || !editor() || clean(heading().value) || hasBody(editor())) {
      return fail('视频或文案区域已有内容或不可用，未再次上传。');
    }
    if (step === 'ready') {
      return { ok: true };
    }
    const array = Uint8Array.fromBase64(bytes);
    const transfer = new DataTransfer();
    transfer.items.add(new File([array], 'jianxu-' + itemId + '.mp4', { type: 'video/mp4' }));
    if (fields.movieKey) {
      root.dataset.jxMovie = fields.movieKey;
    }
    root.dataset.jxUpload = itemId;
    if (input) {
      input.files = transfer.files;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
    } else {
      for (const name of ['dragenter', 'dragover', 'drop']) {
        zone.dispatchEvent(new DragEvent(name, { bubbles: true, cancelable: true, dataTransfer: transfer }));
      }
    }
    if (!await until(() => uploaded() || failed(), 450) ||
        !uploaded()) {
      return fail('未确认上传完成，请检查右侧进度，不要重传。');
    }
    await pause(1200);
    return { ok: true };
  }
  if ((!recheck && step !== 'write') || !uploaded() || root.dataset.jxUpload !== itemId) {
    return fail('当前页未确认本次视频，未填写文案。');
  }
  const mismatch = () => {
    const body = editor();
    const reasons = [];
    if (clean(heading()?.value) !== title) {
      reasons.push('标题');
    }
    if (!body || !matchesBody(body)) {
      if (body) {
        const count = renderedBody(body)?.length;
        reasons.push('正文（输入框' + bodyText(body).length + '字，显示计数' + (count ?? '未知') + '）');
      } else {
        reasons.push('正文框未能唯一定位');
      }
    }
    if (!uploaded()) {
      reasons.push('视频状态');
    }
    if (!linked()) {
      reasons.push('已关联商品');
    }
    if (!protectedPage()) {
      reasons.push('发布保护');
    }
    return reasons.join('、');
  };
  const verifyForm = async () => {
    // Allow the rich text editor and cover recommendations to settle after blur.
    let stable = 0;
    const verified = await until(() => {
      stable = mismatch() ? 0 : stable + 1;
      return stable >= 3;
    }, 16);
    const reason = mismatch();
    if (!verified || reason) {
      return fail('回读不一致，请核对' + (reason || '页面状态变化') + '。保留原内容，禁止重传。');
    }
    if (fields.image) {
      root.dataset.jxReady = itemId;
      const monitor = new MutationObserver(() => {
        if ((!dialog() && !linked()) || failed()) {
          delete root.dataset.jxReady;
          monitor.disconnect();
        }
      });
      monitor.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['src'] });
    }
    if (recheck) {
      // Older hosts do not know about 'rechecked'. Stop their upload path at preflight.
      return { rechecked: true, error: '已复核原视频、商品和文案，请手动确认发布。本次仅复核，' };
    }
    return { ok: true };
  };
  if (recheck) {
    return verifyForm();
  }
  const set = (field, value) => {
    const proto = field instanceof HTMLInputElement ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(field, value);
    field.dispatchEvent(new Event('input', { bubbles: true }));
    field.dispatchEvent(new Event('change', { bubbles: true }));
    field.blur();
  };
  const input = heading();
  const body = editor();
  if (!input || !body || (hasBody(body) && !matchesBody(body))) {
    return fail('正文已有内容或输入框变化，已保留。');
  }
  if (clean(input.value) && clean(input.value) !== title) {
    return fail('标题已有内容，请确认后再继续。');
  }
  if (!input.value) {
    input.focus();
    set(input, title);
    await pause(200);
  }
  if (!linked() || !protectedPage() || !input.isConnected || !body.isConnected || clean(input.value) !== title) {
    return fail('标题或商品已变化，请核对已填内容。');
  }
  if (!hasBody(body)) {
    body.focus();
    if (body.isContentEditable) {
      document.execCommand('insertText', false, description);
      body.blur();
    } else {
      set(body, description);
    }
  }
  await pause(600);
  return verifyForm();
}
