'use strict';

const reviewWindow = process.argv.includes('--batch-review');
const materialWindow = process.argv.includes('--material-review');
const editorWindow = process.argv.includes('--confirmed-editor');
const localOrigin = editorWindow ? 'http://127.0.0.1:18733' : materialWindow ? 'http://127.0.0.1:18732' :
  (reviewWindow ? 'http://127.0.0.1:18731' : 'http://127.0.0.1:18730');
const host = 'creator.guanghe.taobao.com';
const publisher = 'https://' + host + '/page/pubNew/video?pub_url=' +
  encodeURIComponent('https://huodong.taobao.com/wow/z/guang/gg_publish/gg-video?ugc_scene=pc_newcreator_video&pageType=video&site=guangguang') +
  '&pub_scene=gg';
const home = 'https://' + host + '/';
const login = 'https://login.taobao.com/member/login.jhtml?sub=true&redirectURL=' + encodeURIComponent(home);

function browserAgent(agent) {
  // Keep the installed Chromium engine and OS version. Omit the desktop shell tokens.
  return agent.replace(/\s(?:jianxu-guanghe|剪序光合|Electron)\/[^\s]+/gi, '');
}

function allowed(url) {
  try {
    const target = new URL(url);
    return target.protocol === 'https:' && !target.port && !target.username && !target.password &&
      ['taobao.com', 'tmall.com', 'alipay.com'].some(domain =>
        target.hostname === domain || target.hostname.endsWith('.' + domain));
  } catch {
    return false;
  }
}

function matchesPage(url, origin, pathname) {
  if (typeof url !== 'string' || !URL.canParse(url)) {
    return false;
  }
  const target = new URL(url);
  return !target.username && !target.password && target.origin === origin && target.pathname === pathname;
}

function isStage(url) {
  return matchesPage(url, localOrigin, '/guanghe');
}

function isForm(url) {
  return matchesPage(url, 'https://huodong.taobao.com', '/wow/z/guang/gg_publish/gg-video');
}

function isPublisher(url) {
  return matchesPage(url, 'https://' + host, '/page/pubNew/video');
}

function candidates(items) {
  const unique = new Map();
  if (Array.isArray(items)) {
    for (const entry of items.slice(0, 60)) {
      if (/^[1-9][0-9]{0,18}$/.test(entry?.id) && typeof entry.id === 'string' &&
          typeof entry.name === 'string' && entry.name.trim()) {
        const item = { id: entry.id, name: entry.name.trim().slice(0, 100) };
        const cdn = /^https:\/\/(?:img|gw|gw[0-9]|img[0-9])\.alicdn\.com\/[a-zA-Z0-9_/.,@!~-]+\.(?:jpg|jpeg|png|webp)(?:_[a-zA-Z0-9_.!-]+)?$/;
        if (typeof entry.imageUrl === 'string' && entry.imageUrl.length <= 768 && cdn.test(entry.imageUrl)) {
          item.imageUrl = entry.imageUrl;
        }
        unique.set(entry.id, item);
      }
    }
  }
  return [...unique.values()];
}

module.exports = { editorWindow, materialWindow, reviewWindow, localOrigin, publisher, login, home,
  browserAgent, allowed, isStage, isForm, isPublisher, candidates };
