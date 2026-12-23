'use strict';

const libraryIntake = (() => {
  const pending = row => ['queued', 'processing'].includes(row.indexState) && !row.archived;
  const used = refs => refs.filter(ref => ref.shots > 0).length;
  const fileLimit = 1024 ** 3;

  function batches(files) {
    const chunks = [];
    const errors = [];
    let total = 0;
    let part = [];
    for (const file of files) {
      if (!file.size || file.size > fileLimit) {
        errors.push(file.name + (file.size ? ' · 超过 1 GB' : ' · 空文件'));
        continue;
      }
      if (!/\.(mp4|mov|m4v|webm)$/i.test(file.name)) {
        errors.push(file.name + ' · 素材库仅支持 MP4、MOV、M4V、WebM 视频');
        continue;
      }
      if (part.length === 12 || total + file.size > fileLimit) {
        chunks.push(part);
        part = [];
        total = 0;
      }
      total += file.size;
      part.push(file);
    }
    if (part.length) {
      chunks.push(part);
    }
    return { chunks, errors };
  }

  async function upload(files, report) {
    const { chunks, errors } = batches(files);
    const ids = new Set();
    const states = new Map();
    let duplicates = 0;
    let processed = 0;
    for (const chunk of chunks) {
      report.textContent = '正在保存原件和抽帧　' + processed + ' / ' + files.length + '　请保持窗口打开';
      const form = new FormData();
      chunk.forEach(file => form.append('media', file));
      try {
        const result = await request('/library', form);
        result.added.forEach(item => ids.add(item.id));
        for (const item of result.added) {
          if (item.materialMatch) {
            states.set(item.id, item.materialMatch);
          }
        }
        errors.push(...result.errors);
        duplicates += result.duplicates.length;
        processed += chunk.length;
      } catch (error) {
        const reason = error.status ? error.message : '上传结果未知，请在素材库核对';
        errors.push(...chunk.map(file => file.name + ' · ' + reason));
      }
    }
    const added = files.length - errors.length - duplicates;
    report.replaceChildren(create('strong', '', '新增 ' + added + ' 份　重复 ' + duplicates + ' 份'));
    if (states.size) {
      const bound = [...states.values()].filter(state => ['人工绑定', '自动绑定'].includes(state)).length;
      report.append(create('span', '', '　已绑定 ' + bound + ' 份，待核对 ' + (states.size - bound) + ' 份'));
    }
    if (errors.length) {
      const details = create('details');
      details.append(create('summary', '', errors.length + ' 份未确认入库，查看原因'));
      errors.forEach(reason => details.append(create('div', '', reason)));
      report.append(details);
    }
    return ids;
  }

  function updateStatus(root, items, refs) {
    const active = items.filter(row => !row.archived);
    const ready = active.filter(row => row.indexState === 'ready').length;
    const working = active.filter(pending).length;
    const failed = active.filter(row => row.indexState === 'failed').length;
    const multi = active.filter(row => row.multiFrame).length;
    const cited = refs && active.filter(row => used(refs[row.id] || []) > 0).length;
    const progress = create('progress');
    progress.max = active.length || 1;
    progress.value = ready;
    progress.setAttribute('aria-label', '素材索引完成进度');
    const text = create('div');
    text.append(create('strong', '', '已建索引 ' + ready + ' / ' + active.length));
    if (multi) {
      text.append(create('span', '', multi + ' 份多帧识别'));
    }
    if (working) {
      text.append(create('span', '', working + ' 份整理中，可离开本页'));
    }
    if (failed) {
      text.append(create('span', 'intakeError', failed + ' 份识别失败'));
    }
    if (refs) {
      text.append(create('span', '', cited + ' 份已用于成片'));
    } else {
      text.append(create('span', 'intakeError', '引用记录暂不可用'));
    }
    root.replaceChildren(text, progress);
  }

  function watch(list, read, refresh, warning, active, getUploads = () => request('/library/uploads')) {
    let timer;
    let revision = 0;
    const inspecting = () => {
      const video = list.querySelector('video');
      return Boolean(list.querySelector('details[open]:not(.sceneList), .sceneList input:focus') ||
        (video && !video.paused));
    };
    function stop() {
      clearTimeout(timer);
      revision += 1;
    }
    function schedule() {
      stop();
      if (!active() || !read().some(pending)) {
        return;
      }
      const turn = revision;
      timer = setTimeout(async () => {
        if (inspecting() || !active()) {
          schedule();
          return;
        }
        try {
          const updates = await getUploads();
          if (turn !== revision || !active()) {
            return;
          }
          if (inspecting()) {
            schedule();
            return;
          }
          const rows = new Map(updates.map(item => [item.id, item]));
          for (const item of read().filter(pending)) {
            const row = rows.get(item.id);
            if (row) {
              Object.assign(item, row);
            }
          }
          refresh();
          schedule();
        } catch {
          if (turn === revision && active()) {
            warning.textContent = '进度更新中断，重新打开素材库可查看最新结果。';
          }
        }
      }, 1800);
    }
    return { stop, schedule };
  }

  function references(rows) {
    const details = create('details', 'intakeReferences');
    const count = used(rows);
    const label = count ? count + ' 条成片引用' : '选入过，未入镜';
    details.append(create('summary', '', label));
    for (const ref of rows) {
      const parts = ref.file.match(/^成片-(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)-([a-f0-9]{32})\.mp4$/);
      if (!parts) {
        continue;
      }
      const stamp = parts[2] + '/' + parts[3] + ' ' + parts[4] + ':' + parts[5];
      const link = create('a', '', ref.title || ref.file);
      link.href = '/?record=' + parts[7] + '#records';
      link.onclick = event => {
        event.preventDefault();
        workspace.showRecord(ref.file);
      };
      const usage = ref.shots ? ref.shots + ' 镜 · ' + ref.seconds + ' 秒' : '仅选入';
      link.append(create('small', '', stamp + '　' + usage));
      details.append(link);
    }
    return details;
  }

  function similar(item) {
    const details = create('details', 'intakeReferences');
    const body = create('div');
    details.append(create('summary', '', '同类画面'), body);
    details.ontoggle = async () => {
      if (!details.open || body.dataset.state) {
        return;
      }
      body.dataset.state = 'loading';
      body.textContent = '正在按画面查找…';
      try {
        const rows = await request('/library/' + item.id + '/related');
        body.textContent = rows.length ? '按品类和画面相似度推荐，未核对同款。' : '还没有足够相似的同类素材。';
        for (const row of rows) {
          const link = create('a', '', row.name);
          link.href = '/library/' + row.id + '/media';
          link.rel = 'noopener';
          link.target = '_blank';
          link.append(create('small', '', row.id.slice(0, 8) + ' · 打开原件 ↗'));
          body.append(link);
        }
        body.dataset.state = 'ready';
      } catch {
        delete body.dataset.state;
        body.textContent = '暂时无法查询，收起后可重试。';
      }
    };
    return details;
  }

  function indexControl(parent, onStatus) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = '读取后台进度…';
    button.disabled = true;
    parent.append(button);
    let timer;
    let turn = 0;
    let paused;
    async function update(action) {
      const id = ++turn;
      clearTimeout(timer);
      if (action) {
        button.disabled = true;
      }
      try {
        const url = '/library/index/' + (action || 'status');
        const response = await fetch(url, {
          method: action ? 'POST' : 'GET', cache: 'no-store',
          headers: { 'X-Local-Edit': '1' }, body: action ? '{}' : undefined,
          signal: AbortSignal.timeout(5000),
        });
        if (!response.ok) {
          throw new Error('读取进度失败');
        }
        const data = await response.json();
        if (turn !== id) {
          return;
        }
        paused = data.paused;
        button.textContent = (paused ? '继续后台识别' : '暂停后台识别') + ' · ' + data.pending;
        button.title = data.reason || '只控制导入后的识别，当前一条完成后生效，不会删除原片。';
        if (data.reason && !paused && !data.running) {
          button.textContent += ' · ' + data.reason;
        }
        onStatus?.(data);
      } catch {
        if (turn === id) {
          paused = undefined;
          button.textContent = '重新核对后台状态';
        }
      } finally {
        if (turn === id) {
          button.disabled = false;
          timer = setTimeout(() => {
            if (button.isConnected) {
              void update();
            }
          }, 5000);
        }
      }
    }
    button.onclick = () => update(paused === undefined ? undefined : paused ? 'resume' : 'pause');
    void update();
  }

  return { indexControl, pending, used, batches, upload, updateStatus, watch, references, similar };
})();

if (typeof module === 'object') {
  module.exports = libraryIntake;
}
