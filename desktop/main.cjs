'use strict';

const { app, BrowserWindow, WebContentsView, ipcMain, session, dialog, webFrameMain } = require('electron');
const path = require('node:path');
const fileSystem = require('node:fs/promises');
const { spawn } = require('node:child_process');
const {
  editorWindow, materialWindow, reviewWindow, localOrigin: defaultOrigin, publisher, login, home, browserAgent, allowed,
  isStage, isForm, isPublisher, candidates,
} = require('./policy.cjs');
const { guardForm, readShop, inspectForm } = require('./form.cjs');
const { readPlan, runTrial } = require('./trial.cjs');
const { keepSession } = require('./keep-session.cjs');
const { shopProfile, partition } = require('./shop-profile.cjs');
const { materialService } = require('./material-service.cjs');
const { watchProduct, prepareUpload, confirmProduct } = require('./autofill.cjs');
const { matchMovies, pickMatch, selectionForProduct } = require('./matches.cjs');
const { worksUrl, isWorks } = require('./works.cjs');
const { watchWorks } = require('./watch-works.cjs');
const { startMonitor, hasPending } = require('./audit-monitor.cjs');
const { root, release } = require('./paths.cjs');
const { updater } = require('./local-update.cjs');
const { ensureService, startupLog, failureCode, StartFailure } = require('./startup.cjs');
const assist = (release || process.argv.includes('--product-assist')) && !reviewWindow && !editorWindow && !materialWindow &&
  !process.argv.includes('--guanghe-trial');
let observing = false;
let pendingProduct;
let sequence = 0;

const sandbox = { sandbox: true, contextIsolation: true, nodeIntegration: false, webSecurity: true };
const engine = path.resolve(__dirname, '../engine');
const filmPreview = Boolean(release && process.argv.includes('--film-preview'));
let localOrigin = filmPreview ? 'http://127.0.0.1:18738' : defaultOrigin;
let win;
let pane;
let active = false;
let started = false;
let searching = false;
let previewFrame;
let trial;
let running = false;
let browserSession;
let shopSession;
let worksWindow;
const libraryWindows = new Map();
let stopMonitor;
let auditReader;

function monitorStore(delayFirst = false) {
  if (!assist || stopMonitor) {
    return;
  }
  stopMonitor = startMonitor({
    delayFirst,
    origin: localOrigin,
    report: message => {
      if (win && !win.isDestroyed()) {
        win.webContents.send('works-status', message);
      }
    },
    create: () => {
      const view = new BrowserWindow({
        parent: win, show: false, skipTaskbar: true, focusable: false,
        width: 1370, height: 880, webPreferences: { ...sandbox, session: pane.webContents.session,
          backgroundThrottling: false, devTools: false },
      });
      auditReader = view;
      view.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
      view.webContents.on('will-navigate', onNavigation);
      view.webContents.on('will-redirect', onNavigation);
      return view;
    },
  });
}

function stopStoreMonitor() {
  stopMonitor?.();
  stopMonitor = undefined;
  if (auditReader && !auditReader.isDestroyed()) {
    auditReader.destroy();
  }
}

function reportWorks(message) {
  if (win && !win.isDestroyed()) {
    win.webContents.send('works-status', message);
    notify(message);
  }
}

function openWorks() {
  if (!assist || !pane || pane.webContents.isDestroyed()) {
    return;
  }
  if (worksWindow && !worksWindow.isDestroyed()) {
    worksWindow.show();
    worksWindow.focus();
    if (isWorks(worksWindow.webContents.getURL())) {
      worksWindow.webContents.reload();
    }
    return;
  }
  stopStoreMonitor();
  const view = new BrowserWindow({
    width: 1370, height: 880, autoHideMenuBar: true, title: '光合作品 · 核对审核结果',
    webPreferences: { ...sandbox, session: pane.webContents.session, devTools: false },
  });
  worksWindow = view;
  view.setMenu(null);
  const remote = view.webContents;
  remote.setWindowOpenHandler(() => ({ action: 'deny' }));
  remote.on('will-navigate', onNavigation);
  remote.on('will-redirect', onNavigation);
  remote.on('page-title-updated', event => event.preventDefault());
  const status = message => {
    if (!view.isDestroyed()) {
      view.setTitle('剪序 · ' + message);
      reportWorks(message);
    }
  };
  remote.on('did-finish-load', () => {
    shopSession?.observe(remote.getURL());
    if (isWorks(remote.getURL())) {
      status('正在读取光合作品和待审记录…');
      if (stopMonitor?.paused()) {
        stopStoreMonitor();
      }
      monitorStore(true);
      void browserSession.save();
    } else {
      status('请核对店铺登录并打开作品管理');
    }
  });
  watchWorks(remote, localOrigin, () => !view.isDestroyed() && view.isVisible(), status, true);
  view.once('closed', () => {
    worksWindow = undefined;
    if (!win.isDestroyed()) {
      monitorStore();
    }
    void browserSession.save();
  });
  view.loadURL(worksUrl).catch(() => status('无法打开光合作品管理，请检查登录和网络'));
}

async function ready() {
  try {
    const endpoint = materialWindow ? '/materials/status' : (reviewWindow ? '/guanghe/batch/status' : '/setup');
    const flag = editorWindow ? 'confirmedMaterials' : materialWindow ? 'materialMatch' :
      (reviewWindow ? 'batchReview' : 'guangheStage');
    const response = await fetch(localOrigin + endpoint, {
      signal: AbortSignal.timeout(1800), redirect: 'error',
    });
    if (!response.ok) {
      return false;
    }
    const info = await response.json();
    if (filmPreview) {
      return info.filmPreview === true;
    }
    if (editorWindow && info.confirmedMaterials && !info.listingLedger && localOrigin === defaultOrigin) {
      // An earlier desktop process can keep the old server running after its windows close.
      localOrigin = 'http://127.0.0.1:18734';
      return ready();
    }
    return info[flag] === true && (!editorWindow || info.listingLedger === true);
  } catch {
    return false;
  }
}

async function desktopState() {
  const response = await fetch(localOrigin + '/desktop-state', {
    signal: AbortSignal.timeout(2500), redirect: 'error', cache: 'no-store',
  });
  const value = response.ok && await response.json();
  if (!value || value.version !== app.getVersion() || value.owner !== process.pid || typeof value.busy !== 'boolean') {
    throw new Error('剪序本机服务版本不一致');
  }
  return value;
}

const startupFile = () => path.join(app.getPath('userData'), 'startup.log');
const recordStartup = event => startupLog(startupFile(), app.getVersion(), event);

async function serviceStatus() {
  if (!await ready()) {
    return 'offline';
  }
  if (release) {
    try {
      await desktopState();
    } catch {
      return 'other';
    }
  }
  return 'owned';
}

function launchService() {
  const options = release ? [path.join(engine, 'service.py'), String(process.pid)] : ['-m', 'uvicorn',
    editorWindow ? 'confirmed_editor:app' : materialWindow ? 'materials_server:app' :
      (reviewWindow ? 'review_server:app' : 'app:app'),
    '--host', '127.0.0.1', '--port', new URL(localOrigin).port, '--no-access-log', '--no-proxy-headers'];
  // A detached Windows console process can open a visible terminal despite windowsHide.
  const python = release ? release.pythonWindowless : 'py.exe';
  if (filmPreview) {
    options.push('--film-preview');
  }
  const args = release ? [] : ['-3.12'];
  return spawn(python, [...args, '-B', '-X', 'utf8', ...options], {
    cwd: release ? engine : root, windowsHide: true, detached: false, stdio: ['ignore', 'ignore', 'pipe'],
    env: editorWindow ? { ...process.env, JIANXU_EDITOR_PORT: new URL(localOrigin).port } : process.env,
  });
}

async function startEditor() {
  recordStartup('begin');
  await ensureService({ probe: serviceStatus, launch: launchService, record: recordStartup });
}

function notify(message) {
  if (win && !win.isDestroyed() && isStage(win.webContents.getURL())) {
    win.webContents.send('guanghe-status', message);
  }
}

function layout() {
  if (!pane || !win || win.isDestroyed()) {
    return;
  }
  const [width, height] = win.getContentSize();
  const left = Math.max(348, Math.min(462, Math.round(width * 0.31)));
  pane.setBounds({ x: left, y: 62, width: width - left, height: height - 62 });
  pane.setVisible(active);
}

function showStatus() {
  const url = pane.webContents.getURL();
  if (url && allowed(url)) {
    const domain = new URL(url).hostname;
    if (isPublisher(url) && previewFrame && !previewFrame.detached && isForm(previewFrame.url)) {
      notify(assist ? '光合发布页 · 选品助手' : '光合发布页 · 预演中');
    } else if (domain === 'error.taobao.com' || domain === 'err.taobao.com') {
      notify('淘宝返回错误页，请点「光合首页」');
    } else if (domain === 'login.taobao.com' || domain === 'passport.taobao.com') {
      notify('请在右侧完成淘宝登录或验证');
    } else {
      notify(domain);
    }
  }
}

function openPortal(op) {
  started = true;
  pane.webContents.loadURL(op === 'login' ? login : op === 'home' ? home : publisher).catch(error => {
    if (error.code !== 'ERR_ABORTED') {
      notify('光合页面未打开，请检查网络后重试。');
    }
  });
}

function onNavigation(event) {
  if (event.isMainFrame !== false && !allowed(event.url)) {
    event.preventDefault();
    notify('已拦截非淘宝登录或光合页面的跳转');
  }
}

async function protect(frame) {
  if (assist) {
    await frame.executeJavaScript('(' + watchProduct.toString() + ')("install")');
  }
  return frame.executeJavaScript('(' + guardForm.toString() + ')(' + JSON.stringify(trial?.itemId || '') + ',' + assist + ')');
}

async function createPortal() {
  const store = session.fromPartition(partition);
  if (assist) {
    try {
      shopSession = await shopProfile(store);
    } catch {
      dialog.showErrorBox('剪序', '店铺登录无法安全恢复。请检查本机账户和存储空间。');
    }
  }
  store.setUserAgent(browserAgent(store.getUserAgent()));
  store.setPermissionRequestHandler((_web, _permission, answer) => answer(false));
  store.setPermissionCheckHandler(() => false);
  store.on('will-download', event => event.preventDefault());
  pane = new WebContentsView({ webPreferences: { ...sandbox, session: store, devTools: false } });
  win.contentView.addChildView(pane);
  const remote = pane.webContents;
  remote.setWindowOpenHandler(() => ({ action: 'deny' }));
  if (assist) {
    watchWorks(remote, localOrigin, () => active && !win.isDestroyed() && win.isVisible(), reportWorks);
  }
  remote.on('will-navigate', onNavigation);
  remote.on('will-redirect', onNavigation);
  remote.on('did-start-navigation', event => {
    if (event.isMainFrame && !event.isSameDocument) {
      previewFrame = undefined;
      pendingProduct = undefined;
    }
  });
  let recovered = false;
  remote.on('will-redirect', event => {
    if (!event.isMainFrame || !allowed(event.url) ||
        !['err.taobao.com', 'error.taobao.com'].includes(new URL(event.url).hostname)) {
      return;
    }
    // The error page embeds a separate shopping recommendation login.
    // Do not let that frame take over the Guanghe login process.
    event.preventDefault();
    if (recovered) {
      notify('光合未能打开，请核对店铺账号或权限');
      return;
    }
    recovered = true;
    notify('光合返回错误，正在打开淘宝官方登录页');
    setImmediate(() => {
      if (!remote.isDestroyed()) {
        openPortal('login');
      }
    });
  });
  remote.on('did-navigate', () => {
    shopSession?.observe(remote.getURL());
    showStatus();
  });
  remote.on('did-frame-finish-load', (_event, isMain, processId, routingId) => {
    const frame = webFrameMain.fromId(processId, routingId);
    if (isMain) {
      showStatus();
    }
    if (frame && isPublisher(remote.getURL()) && isForm(frame.url)) {
      protect(frame).then(() => {
        if (!frame.detached && isPublisher(remote.getURL()) && isForm(frame.url)) {
          previewFrame = frame;
          showStatus();
          void browserSession.save();
        }
      }).catch(() => {
        if (remote.isDestroyed() || frame.detached || !isPublisher(remote.getURL())) {
          return;
        }
        previewFrame = undefined;
        active = false;
        layout();
        notify('预演保护未加载，请重新打开光合。');
      });
    }
  });
  remote.on('did-fail-load', (_event, code, _reason, url, isMain) => {
    if (isMain && code !== -3) {
      notify('光合页面加载失败，请刷新重试。');
    } else if (!isMain && code !== -3 && allowed(url) &&
        ['passport.taobao.com', 'login.taobao.com'].includes(new URL(url).hostname)) {
      notify('验证页加载失败，请点「光合首页」');
    }
  });
  remote.on('render-process-gone', () => notify('光合页面已关闭，请重新打开。'));
}

async function availableMovies(product) {
  const folder = path.join(root, '.runtime');
  const attempted = new Set();
  const receipts = (await fileSystem.readdir(folder)).filter(name => /^guanghe-upload-[a-f0-9]{64}\.json$/.test(name));
  for (const name of receipts) {
    const receipt = JSON.parse(await fileSystem.readFile(path.join(folder, name), 'utf8'));
    if (receipt.itemId === product.itemId) {
      attempted.add(receipt.movie);
    }
  }
  return matchMovies(localOrigin, product, fetch, attempted);
}

async function action(event, op, term) {
  if (!win || win.isDestroyed() || event.sender !== win.webContents ||
      event.senderFrame !== win.webContents.mainFrame || !isStage(event.senderFrame.url)) {
    return { error: '仅允许剪序本机窗口操作' };
  }
  if (op === 'trial-info') {
    if (!trial) {
      return {};
    }
    const { movie, title, description, product, itemId } = trial;
    return { movie, title, description, product, itemId };
  }
  if (op === 'session-info') {
    return { hasTray: browserSession.hasTray, assist, picker: assist, generatedFill: assist };
  }
  if (running) {
    return { error: '视频处理中，请勿切换页面或重复操作。' };
  }
  if (op === 'replace-product') {
    const old = previewFrame;
    const remote = pane.webContents;
    if (!assist || !active || !win.isVisible() || searching || !old || old.detached ||
        !isPublisher(remote.getURL()) || !isForm(old.url)) {
      return { error: '请等待光合发视频页就绪后再换商品。' };
    }
    const inspect = frame => frame.executeJavaScript('(' + inspectForm.toString() + ')()');
    running = true;
    let replaced = false;
    try {
      const state = await inspect(old);
      if (!state.ready) {
        return { error: '请先关闭右侧弹窗，确认发视频页已就绪。' };
      }
      if (state.dirty) {
        const choice = await dialog.showMessageBox(win, {
          type: 'question', buttons: ['保留当前页', '换商品'], defaultId: 0, cancelId: 0,
          message: '当前表单有视频或未保存内容。确认已处理，离开并更换商品？',
        });
        if (choice.response !== 1) {
          return { error: '已保留当前表单。' };
        }
      }
      if (old !== previewFrame || old.detached || !active || !isPublisher(remote.getURL()) ||
          !isForm(old.url) || (!state.dirty && (await inspect(old)).dirty)) {
        return { error: '页面已变化，请核对后重试。' };
      }
      pendingProduct = undefined;
      previewFrame = undefined;
      replaced = true;
      openPortal('open');
      for (let attempt = 0; attempt < 80; attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 250));
        const next = previewFrame;
        if (!active || !win.isVisible()) {
          break;
        }
        if (!next || next.detached || !isPublisher(remote.getURL()) || !isForm(next.url)) {
          continue;
        }
        const clean = await inspect(next);
        if (!clean.ready) {
          continue;
        }
        if (clean.occupied || clean.dirty) {
          return { replaced, error: '光合恢复了旧表单，请先处理旧内容，未追加商品。' };
        }
        const result = await next.executeJavaScript('(' + readShop.toString() + ')("picker","",false,true)');
        return { replaced, error: result?.error };
      }
      return { replaced, error: '新表单尚未就绪，请检查网络和登录后重试。' };
    } catch {
      return { replaced, error: '未能确认新表单，请核对右侧页面再选品。' };
    } finally {
      running = false;
    }
  }
  if (op === 'watch-product' || op === 'fill-product') {
    const frame = previewFrame;
    const remote = pane.webContents;
    if (!assist || !active || !win.isVisible() || !frame || frame.detached || !isPublisher(remote.getURL()) || !isForm(frame.url)) {
      return { idle: true };
    }
    if (op === 'watch-product') {
      if (observing) {
        return { idle: true };
      }
      observing = true;
      try {
        const product = await frame.executeJavaScript('(' + watchProduct.toString() + ')("take")');
        if (!product || running || !active || !win.isVisible() || frame !== previewFrame || frame.detached ||
            !isPublisher(remote.getURL()) || !isForm(frame.url)) {
          return {};
        }
        if (product.itemId && product.itemId === term?.filledItemId) {
          return { idle: true };
        }
        pendingProduct = undefined;
        if (product.error || !/^[1-9]\d{0,18}$/.test(product.itemId) ||
            typeof product.name !== 'string' || !product.name || product.name.length > 100 ||
            typeof product.image !== 'string' || !product.image || product.image.length > 240) {
          return { error: String(product.error || '商品信息不完整。').slice(0, 120) };
        }
        const association = await frame.executeJavaScript('(' + confirmProduct.toString() + ')(' +
          JSON.stringify(product) + ')');
        if (!association?.ok) {
          return { error: association?.error || '请核对右侧关联商品。' };
        }
        const selection = await selectionForProduct(product, availableMovies);
        if (frame !== previewFrame || frame.detached || !active || !win.isVisible() ||
            !isPublisher(remote.getURL()) || !isForm(frame.url)) {
          return { error: '页面已变化，请重新选品。' };
        }
        const token = ++sequence;
        if (selection.localOnly) {
          return { token, ...selection };
        }
        const { matches } = selection;
        pendingProduct = { product, token, frame, matches, expires: Date.now() + (matches.length ? 300000 : 1200000) };
        return { token, itemId: product.itemId, name: product.name, imageUrl: selection.imageUrl,
          matches: matches.map(({ key, stamp, goal, title, cover, issue, form, score }) =>
            ({ key, stamp, goal, title, cover, issue, form, score })) };
      } catch (error) {
        return { error: '页面已变化或草稿读取失败，请重新选品。' };
      } finally {
        observing = false;
      }
    }
    const choice = pendingProduct;
    pendingProduct = undefined;
    if (!choice || choice.token !== term?.token || choice.frame !== frame || searching ||
        choice.expires <= Date.now() || new URL(event.senderFrame.url).searchParams.get('movie') !== term.movie) {
      return { error: '选品信息已变化，请重新确认。' };
    }
    running = true;
    try {
      if (term.generated === true && !choice.matches.length && (term.saved?.revision === 1 || term.form)) {
        const fresh = await availableMovies(choice.product);
        choice.matches = fresh.filter(row => row.key === term.movie && !row.issue &&
          (term.form ? row.form && row.fingerprint === term.form.fingerprint :
            row.fingerprint === term.saved.fingerprint && row.draft?.revision === term.saved.revision &&
            row.draft.shop === term.saved.shop));
      }
      if (choice.matches[0]?.key !== term.movie) {
        return { error: '推荐成片已变更，请重新核对商品。' };
      }
      const offer = choice.matches.find(row => row.key === term.movie)?.form;
      let expected;
      if (offer && term.form?.fingerprint === offer.fingerprint && term.form.preview === offer.preview &&
          offer.itemId === choice.product.itemId && offer.name === choice.product.name &&
          choice.expires > Date.now() && frame === previewFrame && !frame.detached) {
        const linked = await frame.executeJavaScript('(' + confirmProduct.toString() + ')(' +
          JSON.stringify(choice.product) + ')');
        if (!linked?.ok) {
          return { error: '关联商品已变动，未上传，请重新选品。' };
        }
        const { itemId, name, fingerprint, revision, preview } = offer;
        const response = await fetch(localOrigin + '/guanghe/' + term.movie + '/fill-draft', {
          method: 'POST', redirect: 'error', signal: AbortSignal.timeout(20000),
          headers: { 'Content-Type': 'application/json', 'X-Local-Edit': '1' },
          body: JSON.stringify({ itemId, name, fingerprint, revision, preview }),
        });
        if (!response.ok) {
          return { error: '本机草稿或成片已变化，未上传，请重新选择商品。' };
        }
        const { draft } = await response.json();
        expected = { shop: offer.shop, revision: draft.revision, fingerprint, form: offer };
      } else {
        expected = pickMatch(choice, term, frame, Date.now());
      }
      if (!expected || frame !== previewFrame || !active || !win.isVisible()) {
        return { error: '选品信息已变化，请重新确认。' };
      }
      const result = await prepareUpload({ movie: term.movie, product: choice.product, expected,
        stage: win.webContents, frame, remote, report: notify });
      notify(result.message ? '已核对 · 等待手动发布' : '已暂停 · 请查看左侧提示');
      return result;
    } finally {
      running = false;
    }
  }
  if (op === 'trial') {
    const remote = pane.webContents;
    if (!trial || !active || searching || !previewFrame || previewFrame.detached ||
        !isForm(previewFrame.url) || !isPublisher(remote.getURL()) ||
        new URL(event.senderFrame.url).searchParams.get('movie') !== trial.movie) {
      return { error: '请先打开指定成片和光合发布页，等待预演就绪。' };
    }
    running = true;
    try {
      const result = await runTrial(trial, win.webContents, remote, previewFrame, notify);
      notify(result.error ? '联测已暂停，请核对左侧提示' : '联测已完成 · 未发布');
      return result;
    } catch {
      notify('联测中断，请核对光合页面');
      return { error: '联测异常，请查看光合页面，未自动重试。' };
    } finally {
      running = false;
    }
  }
  if (assist && ['hide', 'open', 'login', 'home', 'refresh'].includes(op)) {
    pendingProduct = undefined;
  }
  if (op === 'hide') {
    active = false;
    layout();
    return {};
  }
  active = true;
  layout();
  if (op === 'open' || op === 'show' || op === 'login' || op === 'home') {
    if (!started || op !== 'show') {
      openPortal(op);
    } else {
      showStatus();
    }
    return {};
  }
  if (op === 'refresh') {
    pane.webContents.reload();
    return {};
  }
  if ((!['search', 'read', 'selected'].includes(op) && !(assist && op === 'picker')) ||
      searching || typeof term !== 'string' ||
      term.length > 100 || (op === 'search' && !term.trim())) {
    return { error: '请输入商品关键词或 ID，等待上次查询结束。' };
  }
  const remote = pane.webContents;
  if (!isPublisher(remote.getURL())) {
    return { error: '请先完成淘宝登录，再点“发视频页”。' };
  }
  const frame = remote.mainFrame.framesInSubtree.find(item => isForm(item.url));
  if (!frame) {
    return { error: '光合表单尚未就绪，请在右侧打开添加商品。' };
  }
  searching = true;
  try {
    await protect(frame);
    const result = await frame.executeJavaScript('(' + readShop.toString() + ')(' +
      JSON.stringify(op) + ',' + JSON.stringify(term.trim()) + ',true)');
    if (!isPublisher(remote.getURL()) || frame.detached) {
      return { error: '页面已切换，请重新查询' };
    }
    if (typeof result?.error === 'string') {
      return { error: result.error.slice(0, 120) };
    }
    const list = candidates(result?.list);
    const pickedIds = new Set(candidates(result?.picked).map(item => item.id));
    const quota = /^[0-6]\/6$/.test(result?.quota) ? result.quota : '';
    return { list, picked: list.filter(item => pickedIds.has(item.id)), quota };
  } catch {
    return { error: '读取未完成，请核对右侧光合页面后重试。' };
  } finally {
    searching = false;
  }
}

async function openLibrary(route, title, item = '') {
  const target = localOrigin + route + (item ? '?item=' + item : '');
  const existing = libraryWindows.get(route);
  if (existing && !existing.isDestroyed()) {
    if (existing.isMinimized()) {
      existing.restore();
    }
    if (item && existing.webContents.getURL() !== target) {
      try {
        await existing.loadURL(target);
      } catch {
        if (!existing.isDestroyed()) {
          dialog.showErrorBox('剪序', '商品切换失败，请核对当前商品。');
        }
        return;
      }
    }
    if (!existing.isDestroyed()) {
      existing.show();
      existing.focus();
    }
    return;
  }
  const child = new BrowserWindow({
    title: '剪序 ' + app.getVersion() + ' · ' + title,
    width: 1390, height: 900, minWidth: 860, minHeight: 620,
    show: false, autoHideMenuBar: true, webPreferences: sandbox,
  });
  libraryWindows.set(route, child);
  child.setMenu(null);
  child.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  child.webContents.on('will-navigate', event => event.preventDefault());
  child.webContents.on('page-title-updated', event => event.preventDefault());
  child.once('closed', () => {
    if (libraryWindows.get(route) === child) {
      libraryWindows.delete(route);
    }
  });
  try {
    await child.loadURL(target);
    if (!child.isDestroyed()) {
      child.show();
      child.focus();
    }
  } catch {
    if (!child.isDestroyed()) {
      child.close();
      dialog.showErrorBox('剪序', title + '未打开，请检查本机服务。');
    }
  }
}

const openShots = () => openLibrary('/shots/', '镜头检索台');
const openFilms = (item = '') => openLibrary('/films/', '成片库', item);

function trayCommands() {
  const pages = [
    ['素材库', '/#library'], ['清洗与复核', '/#review'], ['创作台', '/#desk'],
    ['成片记录', '/#records'], ['选品自动填表', '/guanghe'], ['上架与审核', '/#ledger'],
  ];
  const commands = pages.map(([label, url]) => ({
    label,
    run: async () => {
      const target = localOrigin + url;
      if (win.webContents.getURL() !== target) {
        try {
          await win.loadURL(target);
        } catch (error) {
          if (error.code !== 'ERR_ABORTED') {
            dialog.showErrorBox('剪序', '页面未打开，请检查本机服务。');
          }
        }
      }
    },
  }));
  commands.splice(1, 0, { label: '镜头检索', run: openShots });
  commands.splice(4, 0, { label: '成片库', run: openFilms });
  if (release) {
    commands.push({
      label: '检查更新 · ' + app.getVersion(),
      run: updater({ app, dialog, win, release, state: desktopState,
        isBusy: () => running || searching, save: () => browserSession.save() }),
    });
  }
  return commands;
}

async function createWindow() {
  if (filmPreview) {
    win = new BrowserWindow({
      width: 1440, height: 930, minWidth: 1050, minHeight: 680, show: false,
      title: '剪序 ' + app.getVersion() + ' · 成片库试用 · 原工作台只读',
      autoHideMenuBar: true, backgroundColor: '#17191c', webPreferences: sandbox,
    });
    win.setMenu(null);
    win.webContents.on('page-title-updated', event => event.preventDefault());
    win.webContents.on('will-navigate', event => event.preventDefault());
    win.webContents.setWindowOpenHandler(({ url }) => {
      if (url === localOrigin + '/films/') {
        openFilms();
      } else if (url === localOrigin + '/shots/') {
        openShots();
      }
      return { action: 'deny' };
    });
    win.once('closed', () => app.quit());
    await win.loadURL(localOrigin + '/#library');
    win.show();
    return openFilms();
  }
  if (materialWindow || editorWindow) {
    const ensureService = materialService(() => fetch(localOrigin + '/materials/status', {
      signal: AbortSignal.timeout(3000), redirect: 'error',
    }), startEditor);
    win = new BrowserWindow({
      width: 1430, height: 900, minWidth: 1050, minHeight: 680, autoHideMenuBar: true,
      title: '剪序 · 素材商品复核', backgroundColor: '#151719', webPreferences: sandbox,
    });
    win.setMenu(null);
    const serviceTimer = setInterval(ensureService, 15000);
    win.on('focus', ensureService);
    win.once('closed', () => clearInterval(serviceTimer));
    // Use the product assistant's account for login and audit reads.
    win.webContents.setWindowOpenHandler(({ url }) => {
      const page = new URL(win.webContents.getURL());
      if (editorWindow && page.origin === localOrigin && page.pathname === '/' && [login, home, worksUrl].includes(url)) {
        const target = url === worksUrl ? '--shop-works' : url === login ? '--shop-login' : '--shop-home';
        const child = spawn(process.execPath, [__dirname, '--product-assist', target], {
          detached: true, stdio: 'ignore',
        });
        child.once('error', () => dialog.showErrorBox('剪序', '光合窗口未打开，请从光合桌面版登录。'));
        child.unref();
      }
      return { action: 'deny' };
    });
    win.webContents.on('will-navigate', event => event.preventDefault());
    win.on('closed', () => app.quit());
    if (editorWindow) {
      void hasPending(localOrigin).then(needed => {
        if (needed && !win.isDestroyed()) {
          const child = spawn(process.execPath, [__dirname, '--product-assist', '--audit-background'], {
            detached: true, stdio: 'ignore',
          });
          child.once('error', () => dialog.showErrorBox('剪序', '自动同步启动失败，请打开“同步光合作品”。'));
          child.unref();
        }
      }).catch(() => dialog.showErrorBox('剪序', '未能检查待审记录，请核对本机服务。'));
    }
    const editorStart = process.argv.includes('--ledger') ? '/#ledger' : '/#review';
    return win.loadURL(localOrigin + (editorWindow ? editorStart : '/materials'));
  }
  if (!reviewWindow && process.argv.includes('--guanghe-trial')) {
    trial = await readPlan();
  }
  win = new BrowserWindow({
    width: 1560, height: 950, minWidth: 1050, minHeight: 660, show: false,
    ...(release ? { icon: path.join(path.dirname(process.execPath), 'jianxu.ico') } : {}),
    title: '剪序 · 光合工作台', backgroundColor: '#17191c', autoHideMenuBar: true,
    webPreferences: { ...sandbox, preload: path.join(__dirname, 'preload.cjs'),
      additionalArguments: reviewWindow ? ['--batch-review'] : assist ? ['--product-assist'] : [] },
  });
  win.setMenu(null);
  await createPortal();
  const trayName = assist ? '选品与审核' : reviewWindow ? '批量复核' : '光合预演';
  browserSession = keepSession(win, pane.webContents.session, message => {
    if (assist) {
      reportWorks(message);
    } else {
      notify(message);
    }
  }, () => running || searching, trayName, assist ? trayCommands() : [], shopSession);
  win.on('resize', layout);
  win.on('closed', () => {
    if (!pane.webContents.isDestroyed()) {
      pane.webContents.close();
    }
    app.quit();
  });
  win.webContents.on('will-navigate', event => {
    if (new URL(event.url).origin !== localOrigin) {
      event.preventDefault();
    }
  });
  win.webContents.on('did-start-navigation', (_event, url, sameDocument, isMainFrame) => {
    if (isMainFrame && !sameDocument && !isStage(url)) {
      active = false;
      layout();
    }
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    const page = new URL(win.webContents.getURL());
    const localPage = page.origin === localOrigin && ['/', '/guanghe'].includes(page.pathname);
    if (localPage && url === localOrigin + '/shots/') {
      void openShots();
    } else if (localPage && url.startsWith(localOrigin + '/films/') &&
        /^\/films\/(?:\?item=[1-9]\d{0,18})?$/.test(url.slice(localOrigin.length))) {
      openFilms(new URL(url).searchParams.get('item') || '');
    } else if (assist && localPage && url === worksUrl) {
      openWorks();
    } else if (assist && page.origin === localOrigin && page.pathname === '/' && (url === login || url === home)) {
      win.loadURL(localOrigin + '/guanghe?shop=' + (url === login ? 'login' : 'home'));
    } else if (url === localOrigin + '/web/materials.html' && isStage(win.webContents.getURL())) {
      const child = new BrowserWindow({
        width: 1380, height: 900, minWidth: 1050, minHeight: 680, autoHideMenuBar: true, webPreferences: sandbox,
      });
      child.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
      child.webContents.on('will-navigate', event => event.preventDefault());
      child.loadURL(url);
    } else if (isStage(url)) {
      win.loadURL(url);
    } else if (allowed(url) && isStage(win.webContents.getURL())) {
      pane.webContents.loadURL(url).catch(() => notify('商品页面未打开'));
      active = true;
      layout();
    }
    return { action: 'deny' };
  });
  win.once('closed', stopStoreMonitor);
  if (assist && !process.argv.includes('--shop-works')) {
    monitorStore();
  }
  win.once('ready-to-show', () => {
    if (!assist || !process.argv.includes('--audit-background') || !browserSession.hasTray) {
      win.show();
      win.focus();
    }
  });
  ipcMain.handle('guanghe-action', action);
  if (assist && process.argv.includes('--films')) {
    await win.loadURL(localOrigin + '/#library');
    return openFilms();
  }
  if (assist && process.argv.includes('--shots')) {
    await win.loadURL(localOrigin + '/#library');
    return openShots();
  }
  if (assist && process.argv.includes('--audit-background')) {
    return win.loadURL(localOrigin + '/#ledger');
  }
  if (assist && process.argv.includes('--shop-works')) {
    await win.loadURL(localOrigin + '/#ledger');
    openWorks();
    if (worksWindow && !worksWindow.isDestroyed()) {
      worksWindow.focus();
    }
    return;
  }
  const destination = shopDestination(process.argv);
  const suffix = reviewWindow ? '?review=1' : trial ? '?movie=' + trial.movie :
    destination ? '?shop=' + destination : '';
  return win.loadURL(localOrigin + '/guanghe' + suffix);
}

function shopDestination(args) {
  return args.includes('--shop-login') ? 'login' : args.includes('--shop-home') ? 'home' : '';
}

const profile = editorWindow ? 'JianxuConfirmed' : materialWindow ? 'JianxuMaterials' :
  (reviewWindow ? 'JianxuReview' : assist ? 'JianxuProductAssist' : 'JianxuGuanghe');
app.setPath('userData', path.join(app.getPath('appData'), filmPreview ? 'JianxuFilmPreview' : profile));
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', (_event, args) => {
    if (assist && args.includes('--audit-background')) {
      return;
    }
    if (win && !win.isDestroyed()) {
      win.restore();
      win.show();
      win.focus();
      if (filmPreview) {
        openFilms();
        return;
      }
      if (assist && args.includes('--films')) {
        openFilms();
        return;
      }
      if (assist && args.includes('--shots')) {
        void openShots();
        return;
      }
      if (assist && args.includes('--shop-works')) {
        openWorks();
        return;
      }
      const target = shopDestination(args);
      if (assist && !target && args.includes('--product-assist') && !running && !searching &&
          !isStage(win.webContents.getURL())) {
        win.loadURL(localOrigin + '/guanghe');
        return;
      }
      if (assist && target && isPublisher(pane.webContents.getURL())) {
        notify('当前有发布页面，请保留草稿后从右侧切换账号。');
        return;
      }
      if (target && !reviewWindow && !editorWindow && !materialWindow && !trial && !running && !searching) {
        if (isStage(win.webContents.getURL())) {
          win.webContents.send('shop-destination', target);
        } else {
          win.loadURL(localOrigin + '/guanghe?shop=' + target);
        }
      }
    }
  });
  if (release) {
    app.setAppUserModelId('JianxuLocalStudio');
  }
  let phase = '桌面初始化';
  app.whenReady().then(async () => {
    phase = '本机服务';
    await startEditor();
    phase = '工作台窗口';
    await createWindow();
    recordStartup('window-ready');
  }).catch(error => {
    const logged = recordStartup('failed ' + phase + ' ' + failureCode(error));
    const detail = error instanceof StartFailure ? error.message : phase + '启动失败。';
    dialog.showErrorBox('剪序', detail + (logged ? '\n诊断记录保存在 ' + startupFile() : ''));
    app.quit();
  });
}
