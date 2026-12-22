/**
 * Studio 2.0 Phase 1 · 分区 1「AI 算力与预算」装配（Lane 2 / S3，正典 §4.2-2）。
 *
 * 四个能力 Tab：文本对话 / 图像生成 / 向量检索 / 语音合成；Tab 渲染体在
 * `settings_v2_ai_tabs`，纯模型在 `settings_v2_model`。本文件只做：
 * ① Tab 状态机与 paint；② 预设确认弹窗（**先预览后写盘**，Q3 撤销隔离）；
 * ③ 底部 `GET /api/ai/usage` × `/api/ai/budget` 用量条。
 *
 * 单屏唯一主按钮：每屏只渲染一个 `.btn-primary`；弹窗打开时 `openModal` 把底页
 * 主按钮降级、关闭后还原。
 */
import { btn, el, msgOf } from './settings_v2_dom';
import type {
  PanelHandle,
  SettingsPanelCtx,
  SettingsPayload,
  TabEnv,
} from './settings_v2_contract';
import { budgetText, buildPresetPreview, presetLabel, usageBars } from './settings_v2_model';
import {
  renderChatTab,
  renderImageTab,
  renderTtsTab,
  renderVectorTab,
} from './settings_v2_ai_tabs';

export type AiTabId = 'chat' | 'image' | 'vector' | 'tts';

export const AI_TABS: readonly { id: AiTabId; label: string }[] = Object.freeze([
  { id: 'chat', label: '文本对话' },
  { id: 'image', label: '图像生成' },
  { id: 'vector', label: '向量检索' },
  { id: 'tts', label: '语音合成' },
]);

export interface AiSectionHandle extends PanelHandle {
  tab(): AiTabId;
  refresh(): Promise<void>;
}

export function mountSettingsAiSection(host: HTMLElement, ctx: SettingsPanelCtx): AiSectionHandle {
  let closed = false;
  let tab: AiTabId = 'chat';
  let payload: SettingsPayload | null = null;
  let loadError = '';

  const tabsBar = el('div', 'ms-set2-tabs');
  tabsBar.setAttribute('role', 'tablist');
  const body = el('div', 'ms-set2-ai-body');
  host.replaceChildren(tabsBar, body);
  const tabButtons = new Map<AiTabId, HTMLButtonElement>();

  const env: TabEnv = {
    ctx,
    payload: () => payload,
    refresh: () => refresh(),
    isClosed: () => closed,
  };

  const saveRoutes = async (routes: Record<string, string>, okMsg: string): Promise<void> => {
    await ctx.postSettingsAi({ action: 'set_routes_batch', routes });
    ctx.toast(okMsg, 'ok');
    await refresh();
  };

  const openPreset = (presetId: string): void => {
    const groups = payload?.ai?.profiles?.routing_groups ?? [];
    ctx.openModal({
      title: `应用预设：${presetLabel(presetId)}`,
      confirmLabel: '确认应用',
      build: (b) => {
        try {
          const preview = buildPresetPreview(presetId, groups, payload);
          b.append(el('p', 'ms-set2-note',
            `将改动 ${preview.changedCount} 个场景分组（共 ${Object.keys(preview.routes).length} 个任务）。`
            + '确认后才写盘；未确认前不改任何路由。'));
          const table = el('table', 'ms-set2-table');
          const trh = el('tr');
          for (const h of ['场景分组', '当前', '改为', '任务数']) trh.append(el('th', 'nowrap', h));
          table.append(trh);
          for (const row of preview.rows) {
            const tr = el('tr');
            tr.append(el('td', 'nowrap', row.label), el('td', 'nowrap', row.from));
            tr.append(el('td', 'nowrap ms-set2-to', row.to), el('td', 'nowrap', String(row.taskCount)));
            table.append(tr);
          }
          b.append(table);
        } catch (err) {
          b.append(el('p', 'ms-set2-error', msgOf(err)));
        }
      },
      onConfirm: async () => {
        const preview = buildPresetPreview(presetId, groups, payload);
        try {
          await saveRoutes(preview.routes, '场景路由已应用');
        } catch (err) {
          ctx.toast(`预设应用失败：${msgOf(err)}`, 'err');
          throw err; // 弹窗保持打开，由用户决定下一步
        }
      },
    });
  };

  // ── 底部：近 7 日用量条（四 Tab 共用） ────────────────────────────
  function usageBlock(): void {
    const wrap = el('div', 'ms-set2-usage');
    wrap.append(el('h3', 'ms-set2-h', '近 7 日用量'));
    const bars = el('div', 'ms-set2-bars');
    const note = el('p', 'ms-set2-note', '正在读取用量…');
    wrap.append(bars, note);
    body.append(wrap);
    Promise.all([
      ctx.api.getJSON<{ rows?: Array<Record<string, unknown>> }>('/api/ai/usage?days=7')
        .catch(() => ({ rows: [] })),
      ctx.api.getJSON<{ budget?: Record<string, unknown> }>('/api/ai/budget')
        .catch((): { budget?: Record<string, unknown> } => ({})),
    ]).then(([usage, budget]) => {
      if (closed) return;
      const model = usageBars(usage.rows);
      bars.replaceChildren();
      if (!model.length) bars.append(el('p', 'ms-set2-note', '近 7 日无 AI 调用'));
      for (const bar of model) {
        const row = el('div', 'pbar');
        const nameEl = el('span', 'pbar-name', bar.name);
        nameEl.setAttribute('title', bar.name);
        row.append(nameEl);
        const track = el('span', 'pbar-track');
        const fill = el('span', 'pbar-fill');
        fill.setAttribute('style', `width:${bar.pct}%`);
        track.append(fill);
        row.append(track, el('span', 'pbar-n', `${bar.calls} 次`));
        bars.append(row);
      }
      note.textContent = budgetText(budget.budget);
    }).catch(() => undefined);
  }

  function paint(): void {
    for (const [id, b] of tabButtons) b.setAttribute('aria-selected', id === tab ? 'true' : 'false');
    body.replaceChildren();
    if (loadError) {
      body.append(el('p', 'ms-set2-error', `设置读取失败：${loadError}`));
      return;
    }
    if (tab === 'chat') renderChatTab(body, env, openPreset);
    else if (tab === 'image') renderImageTab(body, env);
    else if (tab === 'vector') renderVectorTab(body, env);
    else renderTtsTab(body, env);
    usageBlock();
  }

  async function refresh(): Promise<void> {
    try {
      payload = await ctx.getSettings();
      loadError = '';
    } catch (err) {
      payload = null;
      loadError = msgOf(err);
    }
    if (!closed) paint();
  }

  for (const t of AI_TABS) {
    const b = btn('ms-set2-tab', t.label);
    b.setAttribute('role', 'tab');
    b.setAttribute('data-ms-set2-tab', t.id);
    b.addEventListener('click', () => {
      tab = t.id;
      paint();
    });
    tabsBar.append(b);
    tabButtons.set(t.id, b);
  }

  void refresh();
  return {
    tab: () => tab,
    refresh,
    destroy: () => {
      closed = true;
      host.replaceChildren();
    },
  };
}
