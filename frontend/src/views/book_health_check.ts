/**
 * `#book` 章节实时一致性与伏笔体检抽屉（Phase 5B · Slice B3 / HR-03）。
 *
 * 复用既有 `GET /api/book/pov/audit?slug=&node=` 返回的 `health` 区块，
 * 在作者定稿前零 LLM 毫秒级呈现：未登记新实体、超期伏笔提醒、设定冲突告警。
 */

import { getJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';

export interface ChapterHealthEntity {
  name: string;
  count: number;
  sample?: string;
}

export interface ChapterHealthHook {
  id: string;
  title: string;
  status: string;
  overdue_chapters: number;
  mentioned_in_chapter?: boolean;
  severity: 'warn' | 'info' | string;
}

export interface ChapterHealthAlert {
  entity_id?: string;
  entity_name: string;
  kind: string;
  severity: string;
  message: string;
}

export interface ChapterHealthPayload {
  new_entities: ChapterHealthEntity[];
  hook_reminders: ChapterHealthHook[];
  consistency_alerts: ChapterHealthAlert[];
  summary?: {
    new_entities_count?: number;
    hook_reminders_count?: number;
    consistency_alerts_count?: number;
    healthy?: boolean;
  };
}

export interface PovAuditWithHealth {
  ok?: boolean;
  health?: ChapterHealthPayload;
  findings?: Array<{ message?: string; severity?: string }>;
}

export function renderChapterHealthHtml(health: ChapterHealthPayload): string {
  const alerts = health.consistency_alerts || [];
  const hooks = health.hook_reminders || [];
  const entities = health.new_entities || [];

  const alertHtml = alerts.length
    ? alerts
        .map(
          (a) =>
            `<li class="ms-bh-item is-warn"><strong>⚠ ${escHtml(a.entity_name)}</strong>：${escHtml(a.message)}</li>`,
        )
        .join('')
    : '<li class="ms-bh-empty">未发现已退场角色复活等设定冲突。</li>';

  const hookHtml = hooks.length
    ? hooks
        .map(
          (h) =>
            `<li class="ms-bh-item ${h.severity === 'warn' ? 'is-warn' : 'is-info'}"><strong>${
              h.severity === 'warn' ? '⏰ 超期伏笔' : '📌 长期伏笔'
            }</strong>：${escHtml(h.title)}（已跨 ${h.overdue_chapters} 章${
              h.mentioned_in_chapter ? ' · 本章已提及' : ''
            }）</li>`,
        )
        .join('')
    : '<li class="ms-bh-empty">当前无超期未收伏笔提醒。</li>';

  const entHtml = entities.length
    ? entities
        .map(
          (e) =>
            `<li class="ms-bh-item is-info"><strong>${escHtml(e.name)}</strong>（出现 ${e.count} 次）${
              e.sample ? `<div class="ms-bh-sample">${escHtml(e.sample)}</div>` : ''
            }</li>`,
        )
        .join('')
    : '<li class="ms-bh-empty">未发现高频未登记的新实体。</li>';

  const healthy = health.summary?.healthy !== false && alerts.length === 0;
  return `
    <div class="ms-bh-status ${healthy ? 'is-ok' : 'is-warn'}" style="margin-bottom:12px;padding:8px 10px;border-radius:6px;background:var(--surface-2,rgba(128,128,128,.08))">
      ${healthy ? '✅ 本章设定一致性与伏笔状态良好，可安心定稿。' : '⚠️ 检测到需要关注的设定冲突或超期伏笔，请核对后再定稿。'}
    </div>
    <section style="margin-bottom:12px">
      <h4 style="margin:0 0 6px;font-size:13px">设定一致性告警（${alerts.length}）</h4>
      <ul style="margin:0;padding-left:18px;font-size:12px;line-height:1.6">${alertHtml}</ul>
    </section>
    <section style="margin-bottom:12px">
      <h4 style="margin:0 0 6px;font-size:13px">伏笔超期提醒（${hooks.length}）</h4>
      <ul style="margin:0;padding-left:18px;font-size:12px;line-height:1.6">${hookHtml}</ul>
    </section>
    <section>
      <h4 style="margin:0 0 6px;font-size:13px">未登记新实体候选（${entities.length}）</h4>
      <ul style="margin:0;padding-left:18px;font-size:12px;line-height:1.6">${entHtml}</ul>
    </section>
  `;
}

export async function openChapterHealthDrawer(
  slug: string,
  nodeId: string,
  opts?: { onProceedFinalize?: () => void },
): Promise<void> {
  const ov = document.createElement('div');
  ov.className = 'ms-pub2-modal-ov';
  ov.setAttribute('role', 'dialog');
  ov.setAttribute('aria-modal', 'true');
  ov.innerHTML = `<div class="ms-pub2-modal" style="max-width:560px">
    <div class="ms-pub2-modal-head">
      <h3 class="ms-pub2-modal-title">🩺 章节定稿前实时体检（零 LLM）</h3>
      <button class="btn btn-ghost btn-sm" type="button" data-bh-close aria-label="关闭">✕</button>
    </div>
    <div class="ms-pub2-modal-body" data-bh-body><p>正在扫描本章设定一致性、伏笔与新实体…</p></div>
    <div class="ms-pub2-modal-foot">
      <button class="btn" type="button" data-bh-close>关闭</button>
      ${
        opts?.onProceedFinalize
          ? '<button class="btn btn-primary" type="button" data-bh-finalize>前往定稿</button>'
          : ''
      }
    </div>
  </div>`;

  const close = (): void => {
    document.removeEventListener('keydown', onKey);
    ov.remove();
  };
  const onKey = (ev: KeyboardEvent): void => {
    if (ev.key === 'Escape') {
      ev.stopPropagation();
      close();
    }
  };
  ov.addEventListener('click', (ev) => {
    const t = ev.target as HTMLElement;
    if (ev.target === ov || t.closest('[data-bh-close]')) {
      close();
      return;
    }
    if (t.closest('[data-bh-finalize]')) {
      close();
      opts?.onProceedFinalize?.();
    }
  });
  document.addEventListener('keydown', onKey);
  document.body.appendChild(ov);

  const bodyEl = ov.querySelector<HTMLElement>('[data-bh-body]');
  try {
    const res = await getJSON<PovAuditWithHealth>(
      `/api/book/pov/audit?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(nodeId)}`,
    );
    const health: ChapterHealthPayload = res.health || {
      new_entities: [],
      hook_reminders: [],
      consistency_alerts: [],
    };
    if (bodyEl) {
      bodyEl.innerHTML = renderChapterHealthHtml(health);
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    if (bodyEl) {
      bodyEl.innerHTML = `<p class="ms-pub2-modal-err">体检失败：${escHtml(msg)}</p>`;
    }
    showToast(`章节体检失败：${msg}`, 'err');
  }
}
