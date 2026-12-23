'use strict';

// Keep process inspection independent of the locked editing controls.
const workflowPanel = (() => {
  let live;
  let shown;
  let page = 'plan';
  let linked;
  let poll;
  const visible = () => !$('workflow').hidden;
  const text = (tag, value, cls = '') => create(tag, cls, value);
  const number = index => String(index + 1).padStart(2, '0');
  const sec = value => Number.isFinite(value) ? Number(value.toFixed(2)) + 's' : '';
  const cutName = shot => transitionChoices.find(([key]) => key === shot.transition)?.[1];
  const note = value => text('p', value, 'wfNote');
  const heading = value => text('h3', value);
  const date = file => file.replace(/^成片-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2}).*$/, '$2/$3 $4:$5:$6');
  const action = (label, click) => {
    const node = text('button', label, 'wfLink');
    node.onclick = click;
    return node;
  };
  function row(label, value, detail) {
    const el = create('div', 'wfRow');
    const body = create('div');
    body.append(text('b', value));
    if (detail) {
      body.append(note(detail));
    }
    el.append(text('small', label), body);
    return el;
  }
  function group(label, id, opened = false) {
    const el = create('details', 'wfGroup');
    el.dataset.key = id;
    el.open = opened;
    el.append(text('summary', label));
    return el;
  }
  function path(names) {
    const nodes = create('div', 'wfPath');
    for (const name of names) {
      nodes.append(text('span', name));
    }
    return nodes;
  }
  function sources(t) {
    return [...(t.inputs || []).map(item => item.name), ...(t.added || [])];
  }
  function shotList(list, t, title) {
    const el = group(title + ' · ' + list.length + ' 镜', 'shots', true);
    const names = sources(t);
    list.forEach((s, i) => {
      const origin = s.generated ? '已生成图' : (s.prompt ? '计划补图' : names[s.source]);
      const meta = [origin, sec(s.anchor), s.description, i ? cutName(s) : ''].filter(Boolean).join(' · ');
      el.append(row(number(i), [s.role, s.text ? '「' + s.text + '」' : ''].filter(Boolean).join('  ') ||
        '无独立台词', meta));
    });
    return el;
  }
  function planView(body, view) {
    const t = view.trace || {};
    body.append(path(['识别商品', '筛选素材', '分析卖点', '编排分镜']));
    if (!view.trace && view.file) {
      body.append(note('这条成片没有保存规划过程，仅能核对实际入片素材。'),
        action('查看实际用镜 →', () => select('movie')));
      return;
    }
    if (!view.trace) {
      body.append(heading('等待一次生成'), note('填写商品信息后点击「一键生成视频」。这里会跟随实际任务更新。'),
        row('01', '识别商品', '读取商品画面，识别品类和可展示的细节。'),
        row('02', '检索与筛选', '优先核对同款与使用授权，记录入选、跳过和需要补拍的素材。'),
        row('03', '规划与校验', '对照卖点证据、AI 初稿和校验后的镜头顺序。'));
      return;
    }
    body.append(heading('创作目标'), text('p', t.goal || '根据已选素材自动编排', 'wfGoal'));
    const events = t.events || [];
    if (events.length) {
      const log = group('执行记录 · ' + events.length + ' 步', 'events', t.state === 'running');
      for (const e of events) {
        log.append(row(sec(e.seconds), e.title, e.detail));
      }
      body.append(log);
    }
    if (t.search) {
      const picked = t.search.picked ?? t.search.items.filter(item => item.selected).length;
      const ranked = group('素材库初选 · ' + t.search.count + ' 条候选，入选 ' + picked + ' 条', 'ranked');
      ranked.append(note('下方分数为初步匹配分。再结合商品证据、可用时段和使用范围选材。列出初排前 12 名及所有入选素材。'));
      if (t.search.product) {
        ranked.append(note('识别商品 · ' + t.search.product));
      }
      if (t.search.group) {
        ranked.append(note('筛选范围 · ' + t.search.group));
      }
      for (const check of t.search.selection || []) {
        const evidence = [check.heard && '原声提及', check.seen && '画面文字提及', check.flavour,
          check.feature, check.state, check.caution];
        ranked.append(row('选材依据', check.name, evidence.filter(Boolean).join(' · ')));
      }
      for (const reason of t.search.excluded || []) {
        ranked.append(note('已排除 · ' + reason));
      }
      for (const item of t.search.items) {
        ranked.append(row(item.selected ? '入选' : '未入选', item.name, [item.productTags?.join('、'), '匹配分 ' + item.score].filter(Boolean).join(' · ')));
      }
      body.append(ranked);
    }
    const inputs = t.inputs || [];
    if (inputs.length) {
      const list = group('输入素材 · ' + inputs.length + ' 份', 'inputs');
      inputs.forEach((item, i) => {
        const skip = t.filtered?.find(f => f.source === i);
        const selected = t.plan?.some(s => s.source === i && !s.generated && !s.prompt);
        const status = skip ? '已过滤 · ' + skip.reason : (selected ? '分镜采用' : '分镜未选');
        list.append(row(item.origin, item.name, t.plan || skip ? status : '候选素材'));
      });
      body.append(list);
    }
    if (t.lookup || t.added?.length || t.candidates?.length) {
      body.append(heading('素材库调用'), note(t.strategy?.sources || t.lookup));
      for (const source of t.commonSources || (t.common ? [t.common] : [])) {
        body.append(row('通用片段', source.name, source.actions.map(cue =>
          cue.action + ' ' + cue.start + '–' + cue.end + ' 秒').join('、') + '。实际截取时间见逐镜来源。'));
      }
      const candidates = t.candidates?.length ? t.candidates : (t.added || []).map(name => ({ name }));
      for (const item of candidates) {
        const used = t.added?.includes(item.name);
        const reason = t.added ? '未加入本次分镜素材' : '待核对';
        const box = row(used ? '已加入' : '候选', item.name, used ? '已交给分镜规划' : reason);
        if (item.id && /^[a-f0-9]{64}$/.test(item.id)) {
          const image = create('img', 'wfThumb');
          image.alt = item.name;
          image.src = '/library/' + item.id + '/thumb';
          image.onerror = () => { image.hidden = true; };
          box.append(image);
        }
        body.append(box);
      }
    }
    const info = t.strategy || t.analysis;
    if (info) {
      body.append(heading('商品分析 · ' + t.model), text('p', info.benefit, 'wfGoal'),
        note([info.product, info.buyer, info.problem].filter(Boolean).join(' · ')));
      if (info.evidence) {
        body.append(note(info.evidence));
      }
      if (info.missing) {
        body.append(row('待核实', info.missing));
      }
    }
    if (t.inventory?.length) {
      const clips = group('候选镜头 · ' + t.inventory.length + ' 个', 'clips');
      const names = sources(t);
      for (const item of t.inventory) {
        const proof = t.analysis?.proof?.includes(item.id) ? '卖点证据 · ' : '';
        clips.append(row('#' + item.id, proof + item.description,
          [names[item.source], sec(item.anchor), item.tags].filter(Boolean).join(' · ')));
      }
      body.append(clips);
    }
    if (t.draft) {
      const draft = group('AI 分镜初稿 · ' + t.draft.shots.length + ' 镜', 'draft');
      draft.append(note(t.draft.prompt));
      for (const item of t.draft.shots) {
        const label = t.draft.scenes ? '镜 ' + item.id : '#' + item.id;
        draft.append(row(label, item.role, [item.visual, item.line].filter(Boolean).join(' · ') || '无独立台词'));
      }
      body.append(draft);
    }
    if (t.polished) {
      body.append(heading('剪辑提示词'), note(t.polished));
    }
    if (t.plan) {
      body.append(shotList(t.plan, t, '规划结果'));
    }
    for (const message of t.notes || []) {
      body.append(note(message));
    }
  }
  function examples(body) {
    const ratio = $('ratio').value;
    const templates = state.sample?.artTemplates;
    if (!templates?.atmosphere?.[ratio]) {
      return;
    }
    body.append(heading('本地试写 · 不发请求，不计费'));
    const input = create('textarea', 'wfScene');
    input.setAttribute('aria-label', '试写生图场景');
    input.maxLength = 600;
    input.rows = 2;
    input.value = live.example ?? '清晨的厨房，木桌靠窗，侧光照进来，平视近景';
    body.append(input);
    const outputs = [];
    for (const mode of ['atmosphere', 'product']) {
      const info = templates[mode][ratio];
      const title = mode === 'product' ? '商品参考图' : '环境空镜';
      const panel = group(title + ' · ' + ratio + ' · ' + info.size, mode, mode === 'atmosphere');
      const output = note('');
      panel.append(note(info.model + ' · ' + info.endpoint), output);
      body.append(panel);
      outputs.push({ output, info });
    }
    input.oninput = () => {
      live.example = input.value;
      for (const { output, info } of outputs) {
        output.textContent = input.value.trim() ? info.prompt.replace('{{scene}}', () => input.value.trim()) :
          '写一句场景描述，预览完整提示词';
      }
    };
    input.oninput();
  }
  function artView(body, view) {
    const t = view.trace;
    const jobs = view.images || [];
    const model = state.sample?.art;
    body.append(path(['场景描述', '组装提示词', '模型生图', '加入分镜']));
    if (!jobs.length) {
      let summary = '当前仅剪已有素材，未调用生图模型';
      if (view.file && !t) {
        summary = '未保存生图请求记录';
      } else if (t?.additions && t.state !== 'ready') {
        summary = '计划补图 ' + t.additions + ' 张，尚未得到场景分镜';
      } else if (!view.file && !t && $('artMode').value !== 'off') {
        summary = '已选择补画面，等待规划';
      }
      body.append(heading(summary), note('原图裁切、视频抽帧和运动补帧都不属于 AI 生图。'),
        row('文生图', '环境空镜', '从目标和分镜整理场景描述，只发送文字。'),
        row('参考图', '商品场景', '发送描述和你确认的单张参考图或视频帧。'),
        row('模型', model || '等待服务配置', '这是当前配置。能否调用取决于账号权限。'),
        note('在「高级编辑 → AI 补画面」启用。生成时可能按张计费，查看工作流不会发起生图。'));
      if (!view.file && !view.active) {
        examples(body);
      }
    }
    const states = { ready: '已生成', running: '请求中', failed: '失败', unknown: '结果待确认', planned: '待生成' };
    for (const job of jobs) {
      const info = job.info || {};
      body.append(heading('第 ' + (job.index + 1) + ' 镜 · ' + (states[job.state] || '未记录')));
      if (info.model) {
        body.append(row('输入', info.reference ? '商品参考图 + 文字' : '文字生成环境空镜',
          [info.model, info.size, info.endpoint].join(' · ')));
      }
      if (job.prompt) {
        body.append(note(job.prompt));
      }
      if (info.prompt) {
        const prompt = group(job.preview ? '预计发送的提示词' : '请求提示词', 'art' + job.index, true);
        prompt.append(note(info.prompt));
        body.append(prompt);
      }
      if (job.state === 'ready' && job.key) {
        const image = create('img', 'wfImage');
        image.src = '/art/' + job.key + '/image';
        image.alt = '第 ' + (job.index + 1) + ' 镜生成图';
        body.append(image);
      }
      if (job.note) {
        body.append(note(job.note));
      }
    }
    if (view.record?.animated) {
      body.append(note('本次另有本机视频动画处理。'));
    }
  }
  function movieView(body, view) {
    const list = view.sources || [];
    const data = view.record || {};
    sourceCompare.entry(body, view);
    body.append(path(['逐镜剪辑', '声音对齐', '导出核对']));
    const quality = data.quality || view.quality;
    if (quality) {
      body.append(heading(quality.status));
      [...quality.blockers, ...quality.warnings].forEach(value => body.append(note(value)));
    }
    if (!list.length) {
      body.append(note(view.file ? '这条旧片未保存逐镜来源。' : '导出后可查看实际时长、原视频取材点和补帧结果。'));
      return;
    }
    const libraryCount = list.filter(s => s.from === '素材库').length;
    const generated = list.filter(s => s.from === '生成').length;
    body.append(heading(list.length + ' 镜 · 素材库 ' + libraryCount + ' 镜 · AI 图 ' + generated + ' 镜'));
    if (data.export) {
      body.append(note([sec(data.actualSeconds ?? list.at(-1)?.end), data.ratio,
        data.voiced ? '有配音' : '无配音'].filter(Boolean).join(' · ')));
    }
    if (data.review) {
      body.append(note(data.review));
    }
    const video = create('video', 'wfPlayer');
    video.controls = true;
    video.playsInline = true;
    video.preload = 'metadata';
    video.src = '/output/' + view.file;
    body.append(video, note('点击成片时间定位镜头。原片区间来自剪辑记录，旧片标注的约数只代表选镜参考点。'));
    list.forEach((item, i) => {
      const s = data.export?.[i] || {};
      const label = [s.role, item.from + item.type, data.interpolated?.includes(i + 1) ? '补帧' : ''].filter(Boolean);
      const clip = sourceCompare.range(item);
      const length = Number.isFinite(item.end) ? '时长 ' + sec(item.end - item.start) : '';
      const detail = [item.name, item.identity, clip, length, i ? cutName(s) : '', s.text].filter(Boolean);
      const box = row('', label.join(' · '), detail.join(' · '));
      box.firstChild.replaceWith(action(sec(item.start), () => {
        video.currentTime = item.start + 0.02;
        video.scrollIntoView({ block: 'nearest' });
        video.play().catch(() => notify('点击播放器继续播放'));
      }));
      body.append(box);
    });
  }
  function paint(keep = false) {
    if (!visible()) {
      return;
    }
    const body = $('flowBody');
    const scroll = keep ? body.scrollTop : 0;
    const groups = new Map([...body.querySelectorAll('details')].map(el => [el.dataset.key, el.open]));
    $('flowTime').textContent = shown.file ? date(shown.file) : (shown.trace?.started?.slice(11) || '');
    $('flowStatus').textContent = shown.status;
    $('flowAction').hidden = Boolean(shown.active || shown.planning || shown.rendering);
    $('flowAction').textContent = shown.file ? '查看成片' : shown.trace?.plan?.length ? '高级编辑分镜' : '去创作台';
    $('flowStatus').dataset.state = shown.state || '';
    $('flowTabs').querySelectorAll('button').forEach(button => {
      button.setAttribute('aria-pressed', String(page === button.dataset.page));
    });
    $('workflow').dataset.layout = page;
    $('flowPick').hidden = !shown.file || shown.file !== workspace.current()?.file || live.active;
    $('flowTime').hidden = !$('flowPick').hidden;
    if (page === 'graph') {
      workflowCanvas.render(body, shown, select, null);
      return;
    }
    body.replaceChildren();
    ({ plan: planView, art: artView, movie: movieView })[page](body, shown);
    if (keep) {
      body.querySelectorAll('details').forEach(el => {
        if (groups.has(el.dataset.key)) {
          el.open = groups.get(el.dataset.key);
        }
      });
    }
    body.scrollTop = scroll;
  }
  function select(name) {
    page = name;
    paint();
  }
  function open(view, name) {
    workspace.enterFlow();
    shown = view;
    $('player').pause();
    $('workflow').hidden = false;
    document.querySelector('main').inert = true;
    $('desk').setAttribute('aria-current', 'page');
    $('flowOpen').setAttribute('aria-current', 'page');
    document.body.classList.add('inFlow');
    $('flowOpen').setAttribute('aria-expanded', 'true');
    select(name);
  }
  function close() {
    $('workflow').hidden = true;
    $('desk').setAttribute('aria-current', 'page');
    $('flowOpen').removeAttribute('aria-current');
    document.body.classList.remove('inFlow');
    document.querySelector('main').inert = document.body.classList.contains('busy');
    $('flowOpen').setAttribute('aria-expanded', 'false');
    $('flowBody').replaceChildren();
  }
  function refresh(view) {
    if (shown === view) {
      paint(true);
    }
  }
  function reset(status) {
    clearTimeout(poll);
    live = { status, images: [], active: true };
    linked = null;
  }
  function detach() {
    linked = null;
    if (live && !live.active && (live.trace || live.file)) {
      const activeView = shown === live;
      live = { status: '等待生成', images: [] };
      if (activeView && visible()) {
        open(live, page);
      }
    }
  }
  function showSelected() {
    const item = workspace.current();
    if (item && !live.active && live.file !== item.file) {
      history(item);
    } else {
      open(live, 'graph');
    }
  }
  function init() {
    live = { status: '等待生成', images: [] };
    $('flowOpen').onclick = () => {
      if (!visible()) {
        showSelected();
      } else {
        select('graph');
      }
    };
    $('flowAction').onclick = () => {
      if (shown.file) {
        workspace.showRecord(shown.file);
      } else {
        workspace.home();
        if (shown.trace?.plan?.length && !document.body.classList.contains('advanced')) {
          $('moreTools').click();
          $('shots').scrollIntoView({ block: 'nearest' });
        }
      }
    };
    $('flowClose').onclick = () => workspace.exitFlow();
    $('flowTabs').querySelectorAll('button').forEach(tab => {
      tab.onclick = () => select(tab.dataset.page);
    });
    document.addEventListener('keydown', event => {
      if (visible() && event.key === 'Escape' && !$('dialog').open && !$('comparison').open) {
        workspace.exitFlow();
        $('flowOpen').focus();
      }
    });
  }
  function preselected(goal, assets, selection) {
    reset('预选完成 · 已选 ' + assets.length + ' 份');
    live.active = false;
    live.trace = { goal, search: selection, inputs: assets.map(item => ({
      name: item.name, origin: '素材库',
    })) };
    if (visible()) {
      open(live, 'graph');
    }
  }
  function search(goal) {
    reset('正在按目标检索素材库');
    live.trace = { goal };
    live.lookup = crypto.randomUUID().replaceAll('-', '');
    open(live, 'graph');
    return live.lookup;
  }
  async function observe(view) {
    if (live !== view || !view.planning) {
      return;
    }
    try {
      const trace = await request('/workflow/' + view.id);
      if (live !== view || !view.planning) {
        return;
      }
      if (view.trace.events?.length !== trace.events.length) {
        view.trace = trace;
        view.status = trace.events.at(-1)?.title || '正在规划';
        refresh(view);
      }
    } catch (err) {
      if (err.status !== 404 && live === view && view.planning) {
        view.status = '过程暂时不可用，等待规划响应';
        refresh(view);
      }
    }
    if (live === view && view.planning) {
      poll = setTimeout(() => observe(view), 850);
    }
  }
  function begin(brief, inputs, auto) {
    const lookup = (live.active && live.lookup) || (studio.auto && studio.picked && studio.lookup);
    studio.lookup = null;
    reset(auto ? '正在读取素材' : '本机规划中');
    live.trace = { goal: brief.prompt, additions: brief.additions,
      inputs: inputs.map(a => ({ name: a.name, origin: a.id ? '素材库' : '输入' })) };
    live.planning = true;
    if (workspace.current()) {
      preview(null);
    }
    open(live, 'graph');
    if (auto) {
      live.id = lookup || crypto.randomUUID().replaceAll('-', '');
      const view = live;
      poll = setTimeout(() => observe(view), 550);
    }
    return live.id;
  }
  function planned(result) {
    clearTimeout(poll);
    live.planning = false;
    live.active = false;
    live.trace = result.workflow || { ...live.trace, plan: result.edit.shots.map(shot => ({
      ...shot, role: shot.purpose, description: shot.query, prompt: shot.scene_prompt,
    })), notes: result.notes };
    linked = result.workflow?.id;
    live.images = (live.trace.previews || []).map(info => ({
      info, preview: true, state: 'planned', index: info.index, prompt: result.edit.shots[info.index].scene_prompt,
    }));
    live.status = '规划完成 · ' + result.edit.shots.length + ' 镜' +
      (live.images.length ? ' · 待生图 ' + live.images.length + ' 张' : ' · 未请求生图');
    if (shown === live && visible()) {
      paint();
    }
  }
  async function imageInfo(view, job) {
    try {
      const info = await request('/art/' + job.key + '/workflow');
      if (info.model) {
        job.info = info;
        job.preview = false;
      } else if (job.state === 'ready') {
        job.note = '此图未保存请求参数。';
      }
    } catch (err) {
      if (job.state !== 'running') {
        job.note = '无法读取此图的请求参数。';
      }
    }
    if (shown === view && page === 'art') {
      paint(true);
    }
  }
  function image(index, key, status) {
    const job = { index, key, state: status, prompt: state.shots[index].scene_prompt };
    const previous = live.images.find(item => item.index === index);
    if (previous?.prompt === job.prompt && (previous.preview || previous.key === key)) {
      job.info = previous.info;
      job.preview = previous.preview;
    }
    live.images = live.images.filter(e => e.index !== index).concat(job).sort((a, b) => a.index - b.index);
    live.active = status === 'running';
    live.status = '第 ' + (index + 1) + ' 镜 · ' + (status === 'ready' ? '补图完成' :
      (status === 'running' ? '正在请求生成画面' : '未完成生图'));
    if (shown === live && visible()) {
      if (page === 'graph') {
        paint(true);
      } else {
        select('art');
      }
    }
    if (status === 'running') {
      const view = live;
      setTimeout(() => {
        if (live === view && view.images.includes(job)) {
          imageInfo(view, job);
        }
      }, 650);
    } else {
      imageInfo(live, job);
    }
  }
  function exporting(show = true) {
    if (!linked && live.file) {
      reset('正在剪辑');
    }
    live.active = true;
    live.file = null;
    live.record = null;
    live.state = '';
    live.sources = [];
    live.status = '正在读取分镜素材';
    live.rendering = true;
    live.timeline = [];
    live.percent = 0;
    if (!show) {
      return;
    }
    if (!visible() || shown !== live) {
      open(live, 'graph');
    } else {
      refresh(live);
    }
  }
  function progress(message, percent) {
    const changed = live.percent !== percent || live.timeline?.at(-1)?.title !== message;
    live.percent = percent;
    live.rendering = true;
    if (changed) {
      live.timeline = [...(live.timeline || []), { title: message, percent }];
    }
    live.status = message + ' · ' + percent + '%';
    if (shown === live && visible()) {
      $('flowStatus').textContent = live.status;
      if (changed && page === 'graph') {
        refresh(live);
      }
    }
  }
  async function loadRecord(view) {
    const id = view.file.match(/-([0-9a-f]{32})\.mp4$/)?.[1];
    if (!id) {
      return;
    }
    try {
      const record = await request('/history/' + id + '/workflow');
      if (view.file?.endsWith(id + '.mp4') && record.export) {
        view.record = record;
        view.trace = record.planning || view.trace;
        view.images = [];
        (record.export || []).forEach((shot, index) => {
          if (shot.generated) {
            const job = { index, key: shot.generated, state: 'ready', prompt: shot.prompt };
            view.images.push(job);
            imageInfo(view, job);
          }
        });
        refresh(view);
      }
    } catch (err) {
      view.status = '过程记录暂不可用，仍可核对素材来源';
      refresh(view);
    }
  }
  function history(item, keepPage = false) {
    const view = { ...item, images: [], status: item.quality?.status || '历史成片 · 已保存到本机' };
    open(view, keepPage ? page : 'graph');
    loadRecord(view);
  }
  function finished(job) {
    live.active = false;
    live.file = job.file;
    live.rendering = false;
    live.quality = job.timing?.quality;
    live.sources = job.timing?.sources || [];
    live.status = job.timing?.batch ? '本机初检通过 ' + job.timing.batch.accepted + ' / ' +
      job.timing.batch.requested + (job.timing.batch.accepted ? ' 条' : ' 条 · 仅供预览') :
      job.timing?.workflowSaved === false ? '视频已保存，过程记录写入失败' : '已完成 · ' +
      live.sources.length + ' 镜，素材库 ' + live.sources.filter(s => s.from === '素材库').length + ' 镜';
    if (job.timing?.batch?.mixed) {
      const batch = job.timing.batch;
      live.status = '混剪已保存 ' + batch.files.length + ' / ' + batch.requested +
        ' 版 · ' + batch.previews + ' 版仅供预览 · 到成片记录切换版本';
    } else if (live.trace?.previewOnly && !job.timing?.batch?.accepted) {
      live.status = '试剪已保存 · 仅供预览，请在第 08 步核对初检结果';
    }
    refresh(live);
    loadRecord(live);
  }
  function failed(err, timeline) {
    if (Array.isArray(timeline)) {
      live.timeline = timeline;
      live.percent = timeline.at(-1)?.percent || 0;
    }
    if (!live?.active && !live?.planning && !live?.images.some(j => ['unknown', 'failed'].includes(j.state))) {
      return;
    }
    clearTimeout(poll);
    const failedView = live;
    if (failedView.id && failedView.planning) {
      request('/workflow/' + failedView.id).then(trace => {
        if (failedView === live) {
          failedView.trace = trace;
          refresh(failedView);
        }
      }).catch(() => {
        failedView.status += ' · 无法读取完整过程';
        refresh(failedView);
      });
    }
    live.active = false;
    live.planning = false;
    live.rendering = false;
    live.state = 'error';
    if (live.lookup && !live.id) {
      live.trace.lookupProduct = err.message?.match(/已识别商品「([^」]+)」/)?.[1];
    }
    live.status = err instanceof TypeError ? '连接中断，请核对任务状态' : err.message;
    for (const job of live.images) {
      if (job.state === 'running') {
        job.state = 'unknown';
      }
    }
    refresh(live);
  }
  return { init, showSelected, close, search, preselected, begin, planned, progress, exporting, finished, history, image, failed, detach,
    key: () => linked };
})();
