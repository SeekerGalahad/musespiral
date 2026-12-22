/**
 * `#material` 二级懒加载模态与媒体模块（Phase 2，设计 §5.2）：
 * 仅在首次打开灯箱、上传文件、新建集合或发起跨素材 AI 综合时动态加载，
 * 不阻塞 `#material` 首屏 chunk 解析。
 */

import { getJSON, postJSON } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import type { MaterialApiClient, MaterialItem } from './api';

const UPLOAD_EXT_RE = /\.(png|jpe?g|gif|webp|pdf|docx|epub|md|markdown|txt)$/i;
const UPLOAD_MAX_BYTES = 8 * 1024 * 1024;
const COLL_COLORS = ['vermilion', 'indigo', 'jade', 'amber', 'slate'] as const;

function humanBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

// ── 1. 图片灯箱（支持 ←/→/Esc 键盘导航）──────────────────────────

export interface LightboxHandle {
  open(startId: string, images: MaterialItem[]): void;
  close(): void;
  isOpen(): boolean;
  destroy(): void;
}

export function createLightbox(host: HTMLElement): LightboxHandle {
  const ov = document.createElement('div');
  ov.className = 'ms-mat2-lightbox';
  ov.setAttribute('role', 'dialog');
  ov.setAttribute('aria-modal', 'true');
  ov.setAttribute('aria-label', '图片预览');
  ov.hidden = true;
  ov.innerHTML =
    '<button type="button" class="ms-mat2-lb-close" data-lb="close" aria-label="关闭预览">✕</button>' +
    '<button type="button" class="ms-mat2-lb-nav prev" data-lb="prev" aria-label="上一张">‹</button>' +
    '<img class="ms-mat2-lb-img" alt="原图">' +
    '<button type="button" class="ms-mat2-lb-nav next" data-lb="next" aria-label="下一张">›</button>' +
    '<div class="ms-mat2-lb-bar"></div>';
  host.appendChild(ov);

  let list: MaterialItem[] = [];
  let idx = 0;

  const paint = (): void => {
    const m = list[idx];
    if (!m) {
      close();
      return;
    }
    const img = ov.querySelector<HTMLImageElement>('.ms-mat2-lb-img');
    const bar = ov.querySelector<HTMLElement>('.ms-mat2-lb-bar');
    if (img) img.src = `/api/materials/file?id=${encodeURIComponent(m.id)}&variant=full`;
    const meta = m.payload?.meta ?? {};
    const dims = meta.width && meta.height ? ` · ${meta.width}×${meta.height}` : '';
    const size = meta.bytes ? ` · ${humanBytes(meta.bytes)}` : '';
    if (bar) {
      bar.textContent = `${m.title || m.id}${dims}${size} (${idx + 1}/${list.length})`;
    }
  };

  const step = (delta: number): void => {
    const next = idx + delta;
    if (next < 0 || next >= list.length) return;
    idx = next;
    paint();
  };

  const close = (): void => {
    ov.hidden = true;
    const img = ov.querySelector<HTMLImageElement>('.ms-mat2-lb-img');
    img?.removeAttribute('src');
  };

  const onClick = (ev: Event): void => {
    const target = ev.target as HTMLElement | null;
    if (target === ov) {
      close();
      return;
    }
    const act = target?.closest<HTMLElement>('[data-lb]')?.getAttribute('data-lb');
    if (act === 'close') close();
    else if (act === 'prev') step(-1);
    else if (act === 'next') step(1);
  };

  const onKey = (ev: KeyboardEvent): void => {
    if (ov.hidden || ev.isComposing || ev.keyCode === 229) return;
    if (ev.key === 'Escape') {
      ev.preventDefault();
      ev.stopPropagation();
      close();
    } else if (ev.key === 'ArrowLeft') {
      ev.preventDefault();
      ev.stopPropagation();
      step(-1);
    } else if (ev.key === 'ArrowRight') {
      ev.preventDefault();
      ev.stopPropagation();
      step(1);
    }
  };

  ov.addEventListener('click', onClick);
  document.addEventListener('keydown', onKey, true);

  return {
    open(startId, images) {
      list = images.slice();
      idx = Math.max(0, list.findIndex((m) => m.id === startId));
      ov.hidden = false;
      paint();
    },
    close,
    isOpen: () => !ov.hidden,
    destroy() {
      ov.removeEventListener('click', onClick);
      document.removeEventListener('keydown', onKey, true);
      ov.remove();
    },
  };
}

// ── 2. 上传托盘（按钮/拖放/粘贴，预检扩展名与 8 MiB 上限）──────────

export interface UploadEntry {
  file: File;
  status: 'ok' | 'bad' | 'big' | 'sending' | 'done' | 'fail';
  msg: string;
}

export function openUploadTray(
  host: HTMLElement,
  files: File[],
  api: MaterialApiClient,
  onDone: () => Promise<void>,
): void {
  const entries: UploadEntry[] = files.map((file) => {
    const bad = !UPLOAD_EXT_RE.test(file.name);
    const big = file.size > UPLOAD_MAX_BYTES;
    return {
      file,
      status: bad ? 'bad' : big ? 'big' : 'ok',
      msg: bad ? '仅支持图片/PDF/DOCX/EPUB/MD/TXT' : big ? '超 8 MiB 上限' : '',
    };
  });

  host.hidden = false;

  const paint = (): void => {
    const canSend = entries.some((e) => e.status === 'ok' || e.status === 'fail');
    host.innerHTML =
      `<div class="ms-mat2-tray-head">` +
      `<span>待上传 ${entries.length} 个文件</span>` +
      `<div class="ms-mat2-acts">` +
      `<button type="button" class="btn btn-primary" data-tray="go"${canSend ? '' : ' disabled'}>开始上传</button>` +
      `<button type="button" class="btn btn-ghost" data-tray="close">收起</button>` +
      `</div></div>` +
      entries
        .map(
          (e, i) =>
            `<div class="ms-mat2-tray-row">` +
            `<span class="badge">${escHtml(e.status)}</span>` +
            `<span>${escHtml(e.file.name)} · ${humanBytes(e.file.size)}</span>` +
            (e.msg ? `<span class="ms-mat2-hint">${escHtml(e.msg)}</span>` : '') +
            `<button type="button" class="btn btn-ghost" data-tray-rm="${i}">✕</button>` +
            `</div>`,
        )
        .join('');
  };

  paint();

  host.onclick = (ev) => {
    const target = ev.target as HTMLElement | null;
    const act = target?.closest<HTMLElement>('[data-tray]')?.getAttribute('data-tray');
    if (act === 'close') {
      host.hidden = true;
      host.innerHTML = '';
      return;
    }
    const rm = target?.closest<HTMLElement>('[data-tray-rm]')?.getAttribute('data-tray-rm');
    if (rm != null) {
      entries.splice(Number(rm), 1);
      if (!entries.length) {
        host.hidden = true;
        host.innerHTML = '';
      } else {
        paint();
      }
      return;
    }
    if (act === 'go') {
      void (async () => {
        for (const e of entries) {
          if (e.status !== 'ok' && e.status !== 'fail') continue;
          e.status = 'sending';
          e.msg = '上传中…';
          paint();
          try {
            const res = await api.uploadFile(e.file);
            e.status = 'done';
            e.msg = res.dedup ? '幂等命中' : '已入库';
          } catch (err) {
            e.status = 'fail';
            e.msg = err instanceof Error ? err.message : String(err);
          }
          paint();
        }
        const fails = entries.filter((e) => e.status === 'fail').length;
        await onDone();
        showToast(fails ? `上传完成，${fails} 个失败` : '上传完成', fails ? 'err' : 'ok');
      })();
    }
  };
}

// ── 3. 新建手工集合模态 ──────────────────────────────────────────

export function openNewCollectionModal(
  host: HTMLElement,
  api: MaterialApiClient,
  onCreated: () => Promise<void>,
): void {
  let color: string = 'indigo';
  const ov = document.createElement('div');
  ov.className = 'ms-mat2-modal-ov';
  ov.innerHTML =
    `<div class="ms-mat2-modal" role="dialog" aria-modal="true" aria-label="新建集合">` +
    `<h3>新建手工集合</h3>` +
    `<input class="input" data-nc-name maxlength="24" placeholder="集合名称（≤24 字符）">` +
    `<div class="ms-mat2-dots" data-nc-dots></div>` +
    `<div class="ms-mat2-acts">` +
    `<button type="button" class="btn btn-ghost" data-nc="cancel">取消</button>` +
    `<button type="button" class="btn btn-primary" data-nc="ok">创建</button>` +
    `</div></div>`;

  const paintDots = (): void => {
    const box = ov.querySelector<HTMLElement>('[data-nc-dots]');
    if (!box) return;
    box.innerHTML = COLL_COLORS.map(
      (c) =>
        `<button type="button" class="ms-mat2-color-dot${color === c ? ' on' : ''}" data-nc-col="${c}" style="background:var(--${c},var(--ink-2))" aria-label="颜色 ${c}"></button>`,
    ).join('');
  };

  paintDots();
  host.appendChild(ov);
  ov.querySelector<HTMLInputElement>('[data-nc-name]')?.focus();

  const close = (): void => ov.remove();

  ov.addEventListener('click', (ev) => {
    const t = ev.target as HTMLElement | null;
    if (t === ov || t?.closest('[data-nc="cancel"]')) {
      close();
      return;
    }
    const colBtn = t?.closest<HTMLElement>('[data-nc-col]');
    if (colBtn) {
      color = colBtn.getAttribute('data-nc-col') || 'indigo';
      paintDots();
      return;
    }
    if (t?.closest('[data-nc="ok"]')) {
      const name = ov.querySelector<HTMLInputElement>('[data-nc-name]')?.value.trim() ?? '';
      if (!name) {
        showToast('集合名称不能为空', 'err');
        return;
      }
      void api
        .mutateCollection({ action: 'create', name, color })
        .then(async () => {
          close();
          showToast(`已创建集合「${name}」`, 'ok');
          await onCreated();
        })
        .catch((err: unknown) => {
          showToast(`创建失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        });
    }
  });
}

// ── 4. 跨素材 AI 综合面板 ──────────────────────────────────────────

export function openSynthesisModal(
  host: HTMLElement,
  materialIds: string[],
  onAdopted: () => Promise<void>,
): void {
  if (materialIds.length < 2 || materialIds.length > 8) {
    showToast('请选择 2–8 篇素材再发起 AI 综合', 'err');
    return;
  }
  const ov = document.createElement('div');
  ov.className = 'ms-mat2-modal-ov';
  ov.innerHTML =
    `<div class="ms-mat2-modal ms-mat2-syn-modal" role="dialog" aria-modal="true" aria-label="跨素材 AI 综合">` +
    `<div class="ms-mat2-dhead"><h3>跨素材 AI 综合（${materialIds.length} 篇）</h3>` +
    `<button type="button" class="btn btn-ghost" data-syn="close">✕</button></div>` +
    `<div class="ms-mat2-syn-body"><p class="ms-mat2-hint">正在提交综合任务…</p></div>` +
    `</div>`;
  host.appendChild(ov);

  let closed = false;
  let runId = '';
  const body = ov.querySelector<HTMLElement>('.ms-mat2-syn-body')!;

  const close = (): void => {
    closed = true;
    ov.remove();
  };

  ov.addEventListener('click', (ev) => {
    const t = ev.target as HTMLElement | null;
    if (t === ov || t?.closest('[data-syn="close"]')) {
      close();
      return;
    }
    const adoptTarget = t?.closest<HTMLElement>('[data-syn-adopt]')?.getAttribute('data-syn-adopt');
    if (adoptTarget && runId) {
      void postJSON<{ slug?: string }>('/api/agent/adopt', {
        run_id: runId,
        target: adoptTarget,
        confirm: true,
      })
        .then(async (d) => {
          close();
          if (adoptTarget === 'compose') {
            showToast(`已建创作会话：${d.slug || ''}`, 'ok');
            window.location.hash = '#compose';
          } else {
            showToast('已存为衍生素材', 'ok');
            await onAdopted();
          }
        })
        .catch((err: unknown) => {
          showToast(`采纳失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        });
    }
  });

  void (async () => {
    try {
      const start = await postJSON<{ run_id: string }>('/api/agent/run', {
        plan: 'synthesis_v1',
        material_ids: materialIds,
        confirm: true,
      });
      runId = start.run_id;
      for (let i = 0; i < 300 && !closed; i += 1) {
        const res = await getJSON<{
          run?: { status?: string; error?: string; steps?: Array<{ task?: string; out_text?: string; id?: string; status?: string }> };
        }>(`/api/agent/runs?id=${encodeURIComponent(runId)}`);
        const run = res.run ?? {};
        if (run.status === 'done') {
          const text =
            (run.steps ?? []).find((s) => s.task === 'agent_synthesize')?.out_text ?? '（综合完成）';
          body.innerHTML =
            `<pre class="ms-mat2-pre">${escHtml(text)}</pre>` +
            `<div class="ms-mat2-acts">` +
            `<button type="button" class="btn btn-primary" data-syn-adopt="material">存为素材</button>` +
            `<button type="button" class="btn" data-syn-adopt="compose">发起创作会话</button>` +
            `</div>`;
          return;
        }
        if (run.status === 'failed' || run.status === 'budget_stopped' || run.status === 'interrupted') {
          body.innerHTML = `<p class="ms-mat2-hint">运行结束（${escHtml(run.status)}）：${escHtml(run.error || '')}</p>`;
          return;
        }
        body.innerHTML = `<p class="ms-mat2-hint">正在执行步 ${(run.steps ?? []).length}…</p>`;
        await new Promise((r) => setTimeout(r, 900));
      }
    } catch (err) {
      if (!closed) {
        body.innerHTML = `<p class="ms-mat2-hint">综合失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
      }
    }
  })();
}
