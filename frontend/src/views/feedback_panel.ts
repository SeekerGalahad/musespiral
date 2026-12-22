/**
 * 受众反馈导入面板 + `#insight` 聚类入篮闭环（B1-3 → B3-S4 增强）。
 *
 * 按需动态导入，绝不进入首屏 `dist/app.js`。
 *
 * B3-S4 增量（正典=WaveB3 设计 2026-12-07 §3.5.3-5 / §四 B3-S4 Done Criteria 2）：
 *  1. 本地文件选择/拖拽（`.txt/.csv/.json`，**前端先校验 ≤ 2 MB**）→ `FileReader` 填入
 *     `#fb-text` 并按扩展名切 `format`；
 *  2. 聚类卡完整渲染：`kind` 徽章（pain_point/question/danmaku_peak）、`high_intent`
 *     高意向徽章、提及次数与分值、可展开的 `sample_quotes` 原话引用；
 *  3. 每条洞察双按钮：「🧺 加入创作篮」（`stagingTray.add`，id=`fb:<content_hash>`）与
 *     「⚡ 启动创作会话」（`#compose?from=insight&title=…&mids=<persistedId>`，复接
 *     Wave A `context_banners.ts`）；
 *  4. `enhanceInsightRadar()`：对 `#insight #radar-body .radar-row` 无侵入追加「🧺 入篮」
 *     按钮（`dataset.trayWired` 幂等 + MutationObserver 跟随雷达重渲染）。
 *
 * 聚类**只用确定性算法**（服务端 `core/discovery/feedback.py`）：本块零新增 LLM 调用，
 * `use_ai` 勾选与否都只是透传给既有 `POST /api/feedback/import`。
 *
 * 后端口径（实测 2026-12-08 `services/feedback_service.py`）：
 *  - 响应 `insights[]` 每项 `{topic, kind, count, score, platform, sample_quotes,
 *    timestamp_s, high_intent, content_hash}`（`FeedbackInsight.to_dict`）；
 *  - `persisted.material_ids` **与 insights 同序同长**（`_persist_insights` 逐条 append），
 *    故第 i 条洞察的素材 id 即 `material_ids[i]`。
 */

import { postJSON, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray, type TrayAddInput } from '../core/staging_tray';
import { buildWorkflowHash } from '../core/workflow_context';
import { mountBookmarkletBar } from './feedback_bookmarklet';
import { mountFeedbackLoopSection } from './insight_feedback_loop';
import './feedback_panel.css';

export interface FeedbackImportRequest {
  text?: string;
  file?: string;
  source_url?: string;
  max_items?: number;
  format?: 'auto' | 'text' | 'json' | 'csv';
  platform?: string;
  use_ai?: boolean;
  persist?: boolean;
}

export interface FeedbackInsightItem {
  topic?: string;
  kind?: string;
  count?: number;
  score?: number;
  platform?: string;
  sample_quotes?: string[];
  high_intent?: boolean;
  content_hash?: string;
  timestamp_s?: number | null;
}

export interface FeedbackImportPayload {
  ok: boolean;
  mode?: string;
  platform?: string;
  total_raw?: number;
  filtered_noise?: number;
  kept_comments?: number;
  insights?: FeedbackInsightItem[];
  persisted?: { added?: number; skipped?: number; material_ids?: string[] };
  [key: string]: unknown;
}

/** 前端文件上限（设计 §二 B3-S4 风险行：≤ 2 MB，防大文件卡顿）。 */
export const MAX_FEEDBACK_FILE_BYTES = 2 * 1024 * 1024;
export const FEEDBACK_FILE_ACCEPT = '.txt,.csv,.json';
/** 引用证据单条截断（服务端已限 3 条；此处只防超长行撑爆卡片）。 */
export const QUOTE_MAX = 160;
export const TOPIC_MAX = 80;
const KIND_LABELS: Record<string, string> = {
  pain_point: '痛点',
  question: '疑问',
  danmaku_peak: '弹幕高峰',
};

export const feedbackKindLabel = (kind: unknown): string => KIND_LABELS[String(kind ?? '')] ?? '洞察';

/** 扩展名 → 解析格式（未知按纯文本；`auto` 只在用户显式选时保留）。 */
export function formatFromFileName(name: string): 'text' | 'json' | 'csv' {
  const lower = String(name ?? '').toLowerCase();
  if (lower.endsWith('.json')) return 'json';
  if (lower.endsWith('.csv')) return 'csv';
  return 'text';
}

export interface FeedbackFileCheck { ok: boolean; reason?: string }

/** 前端预算：类型 + 体积（超限不发请求，直接给中文原因）。 */
export function checkFeedbackFile(
  file: { name?: unknown; size?: unknown } | null | undefined,
): FeedbackFileCheck {
  if (!file) return { ok: false, reason: '未选择文件' };
  const size = Number(file.size);
  if (!Number.isFinite(size) || size < 0) return { ok: false, reason: '读取文件大小失败' };
  if (size > MAX_FEEDBACK_FILE_BYTES) {
    const mb = (size / (1024 * 1024)).toFixed(1);
    return { ok: false, reason: `文件 ${mb} MB 超过 2 MB 上限，请先裁剪后再导入` };
  }
  const name = String(file.name ?? '');
  if (name && !/\.(txt|csv|json)$/i.test(name)) {
    return { ok: false, reason: '只支持 .txt / .csv / .json 文本文件' };
  }
  return { ok: true };
}

/**
 * `persisted.material_ids` 归一：**保位**（服务端 `_persist_insights` 逐条 append，
 * 下标与 `insights[]` 一一对应；过滤空位会让 id 错配到别人的洞察）。
 * 非字符串项落 `''`，长度与原始数组一致。
 */
export const persistedIdsOf = (payload: FeedbackImportPayload | null | undefined): string[] => {
  const ids = payload?.persisted?.material_ids;
  if (!Array.isArray(ids)) return [];
  return ids.map((v) => (typeof v === 'string' ? v.trim() : ''));
};

/** 第 i 条洞察的落库素材 id（同序对齐；缺位返回 ''）。 */
export const persistedIdFor = (
  payload: FeedbackImportPayload | null | undefined,
  index: number,
): string => persistedIdsOf(payload)[index] ?? '';

/**
 * 洞察 → 创作篮条目（设计 §3.5.3-5 原文：`id='fb:'+content_hash`、`kind='material'`、
 * `ref={materialId, quotes}`）。`topic` 空则返回 null（不往篮里塞无名条目）。
 */
export function buildInsightTrayInput(
  ins: FeedbackInsightItem | null | undefined,
  persistedId = '',
  platform = '',
): TrayAddInput | null {
  const topic = String(ins?.topic ?? '').trim().slice(0, TOPIC_MAX);
  if (!topic) return null;
  const hash = String(ins?.content_hash ?? '').trim();
  const quotes = Array.isArray(ins?.sample_quotes)
    ? ins.sample_quotes.map((q) => String(q ?? '').trim()).filter(Boolean).slice(0, 3)
    : [];
  const plat = String(platform || ins?.platform || '').trim();
  return {
    id: `fb:${hash || topic}`,
    kind: 'material',
    title: topic,
    subtitle: `${plat || '受众'}受众痛点`,
    ref: { materialId: String(persistedId ?? '').trim(), quotes },
  };
}

/** 「⚡ 启动创作会话」跳转串（复用 Wave A 跨视图上下文契约）。 */
export function composeInsightHash(
  ins: FeedbackInsightItem | null | undefined,
  persistedId = '',
): string {
  const topic = String(ins?.topic ?? '').trim().slice(0, TOPIC_MAX);
  return buildWorkflowHash('compose', {
    from: 'insight',
    title: topic,
    mids: String(persistedId ?? '').trim() || undefined,
  });
}

/** POST /api/feedback/import {confirm:true, text?, file?, format?, platform?, use_ai?, persist?} */
export function importAudienceFeedback(
  payload: FeedbackImportRequest,
  opts?: RequestOptions,
): Promise<FeedbackImportPayload> {
  return postJSON<FeedbackImportPayload>(
    '/api/feedback/import',
    { confirm: true, ...payload },
    opts,
  );
}

// ── 聚类卡渲染 ────────────────────────────────────────────────────────

const quoteList = (quotes: string[]): string => {
  if (!quotes.length) return '<p class="action-hint">该聚类暂无原话引用。</p>';
  return `<ul class="fb-quotes">${quotes
    .map((q) => `<li>「${escHtml(String(q).slice(0, QUOTE_MAX))}」</li>`)
    .join('')}</ul>`;
};

export function insightCardHtml(ins: FeedbackInsightItem, index: number, persistedId: string): string {
  const topic = String(ins.topic ?? '').trim() || '(无标题)';
  const kind = String(ins.kind ?? 'question');
  const quotes = Array.isArray(ins.sample_quotes)
    ? ins.sample_quotes.map((q) => String(q ?? '').trim()).filter(Boolean).slice(0, 3)
    : [];
  const high = ins.high_intent === true
    ? '<span class="badge warn" title="服务端判定为高意向">高意向</span>'
    : '';
  const stamp = typeof ins.timestamp_s === 'number' && ins.timestamp_s >= 0
    ? `<span class="muted">@${escHtml(String(ins.timestamp_s))}s</span>`
    : '';
  const quoteBody = quotes.length
    ? `<details class="fb-quotes-details"><summary>引用证据 ${quotes.length} 条</summary>${quoteList(quotes)}</details>`
    : quoteList(quotes);
  return `<div class="fb-card" data-fb-card="${index}">
      <div class="fb-card-head">
        <span class="badge">${escHtml(feedbackKindLabel(kind))}</span>
        ${high}
        <span class="fb-card-topic">${escHtml(topic)}</span>
        <span class="muted">×${Number(ins.count ?? 1)} · 分值 ${Number(ins.score ?? 0)}</span>
        ${stamp}
      </div>
      ${quoteBody}
      <div class="action-row fb-card-acts">
        <button class="btn" type="button" data-fb-tray="${index}">🧺 加入创作篮</button>
        <button class="btn btn-ghost" type="button" data-fb-session="${index}"${persistedId ? '' : ' title="未写入素材库：仅带标题跳转"'}>⚡ 启动创作会话</button>
      </div>
    </div>`;
}

// ── 面板 ──────────────────────────────────────────────────────────────

export interface FeedbackPanelOptions {
  onImported?: (res: FeedbackImportPayload) => void;
}

export function mountFeedbackPanel(
  host: HTMLElement | null,
  opts: FeedbackPanelOptions = {},
): void {
  if (!host) return;
  if (host.dataset.fbMounted === '1') return;
  host.dataset.fbMounted = '1';

  host.innerHTML = `
    <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line)">
      <div class="action-row" style="margin-bottom:8px">
        <select class="input" id="fb-format" aria-label="输入格式" style="width:auto">
          <option value="auto">自动识别 (text/json/csv)</option>
          <option value="text">纯文本/弹幕</option>
          <option value="json">JSON</option>
          <option value="csv">CSV</option>
        </select>
        <input class="input" id="fb-platform" value="bilibili" placeholder="平台 (bilibili/wechat/xhs)" aria-label="来源平台" style="width:140px">
        <label class="field" style="margin:0"><input type="checkbox" id="fb-ai">AI 聚类</label>
        <label class="field" style="margin:0"><input type="checkbox" id="fb-persist" checked>写入素材库</label>
        <button class="btn btn-primary" id="fb-submit" type="button" style="margin-left:auto">提取痛点并导入</button>
      </div>
      <div class="action-row" style="margin-bottom:8px">
        <input class="input" id="fb-url" type="url" placeholder="粘贴 B 站视频/弹幕、HN 或公开评论/RSS 链接一键拉取…" aria-label="公开反馈链接" style="flex:1">
        <button class="btn" id="fb-fetch-url" type="button">🔗 链接拉取</button>
      </div>
      <div class="fb-drop" id="fb-drop">
        <span>📄 选择或拖入评论文件（.txt / .csv / .json，≤ 2 MB）：</span>
        <input type="file" id="fb-file" accept="${FEEDBACK_FILE_ACCEPT}" aria-label="选择反馈文件">
      </div>
      <textarea class="input" id="fb-text" rows="4" placeholder="粘贴评论区或 B 站弹幕（每行一条，或 JSON/CSV）…" style="width:100%"></textarea>
      <div id="fb-result" style="margin-top:8px"></div>
    </div>
  `;
  mountBookmarkletBar(host);

  const submitBtn = host.querySelector<HTMLButtonElement>('#fb-submit');
  const urlEl = host.querySelector<HTMLInputElement>('#fb-url');
  const fetchUrlBtn = host.querySelector<HTMLButtonElement>('#fb-fetch-url');
  const textEl = host.querySelector<HTMLTextAreaElement>('#fb-text');
  const fmtEl = host.querySelector<HTMLSelectElement>('#fb-format');
  const platEl = host.querySelector<HTMLInputElement>('#fb-platform');
  const aiEl = host.querySelector<HTMLInputElement>('#fb-ai');
  const persistEl = host.querySelector<HTMLInputElement>('#fb-persist');
  const resEl = host.querySelector<HTMLElement>('#fb-result');
  const dropEl = host.querySelector<HTMLElement>('#fb-drop');
  const fileEl = host.querySelector<HTMLInputElement>('#fb-file');
  let last: FeedbackImportPayload | null = null;

  /** 文件 → 文本框 + format（超 2 MB / 类型不符直接拒绝，不发任何请求）。 */
  const readFileInto = (file: File | null | undefined): void => {
    const check = checkFeedbackFile(file);
    if (!check.ok) {
      showToast(check.reason ?? '文件不可用', 'err');
      return;
    }
    const f = file as File;
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result ?? '');
      if (textEl) textEl.value = text;
      if (fmtEl) fmtEl.value = formatFromFileName(f.name);
      showToast(`已读入 ${f.name}（${text.length} 字符）`, 'ok');
    };
    reader.onerror = () => showToast('读取文件失败，请改用粘贴', 'err');
    reader.readAsText(f, 'utf-8');
  };

  fileEl?.addEventListener('change', () => {
    readFileInto(fileEl.files?.[0] ?? null);
    fileEl.value = '';
  });
  if (dropEl) {
    dropEl.addEventListener('dragover', (ev) => {
      ev.preventDefault();
      dropEl.classList.add('is-over');
    });
    dropEl.addEventListener('dragleave', () => dropEl.classList.remove('is-over'));
    dropEl.addEventListener('drop', (ev) => {
      ev.preventDefault();
      dropEl.classList.remove('is-over');
      const file = ev.dataTransfer?.files?.[0];
      if (file) readFileInto(file);
    });
  }

  const trayAdd = (index: number): void => {
    const ins = last?.insights?.[index];
    const input = buildInsightTrayInput(ins, persistedIdFor(last, index), last?.platform ?? '');
    if (!input) return showToast('该洞察缺少标题，未入篮', 'err');
    const res = stagingTray.add(input);
    if (res.truncated) showToast('创作篮已满（最多 50 条），最旧一条已移出', 'info');
    else showToast(res.replaced ? '创作篮里已有该洞察，已刷新条目' : '已加入创作篮', 'ok');
  };

  const startSession = (index: number): void => {
    const ins = last?.insights?.[index];
    const mid = persistedIdFor(last, index);
    window.location.hash = composeInsightHash(ins, mid);
    if (!mid) showToast('该洞察未写入素材库：已带标题跳转（勾选「写入素材库」可携带素材 id）', 'info');
  };

  if (resEl) {
    resEl.addEventListener('click', (ev) => {
      const target = ev.target as Element | null;
      const trayBtn = target?.closest<HTMLElement>('[data-fb-tray]');
      if (trayBtn) return trayAdd(Number(trayBtn.getAttribute('data-fb-tray')));
      const sesBtn = target?.closest<HTMLElement>('[data-fb-session]');
      if (sesBtn) startSession(Number(sesBtn.getAttribute('data-fb-session')));
    });
  }

  const applyImported = (res: FeedbackImportPayload): void => {
    last = res;
    const insights = Array.isArray(res.insights) ? res.insights : [];
    const added = res.persisted?.added ?? 0;
    if (resEl) {
      resEl.innerHTML =
        `<p class="action-hint">解析 ${res.total_raw ?? 0} 条，过滤噪声 ${res.filtered_noise ?? 0} 条，提取 ${insights.length} 个高频洞察${added ? `（已入库 ${added} 条）` : ''}${res.mode === 'ai' ? ' · AI 聚类' : ' · 确定性聚类'}。</p>` +
        (insights.length
          ? insights.map((ins, i) => insightCardHtml(ins, i, persistedIdFor(res, i))).join('')
          : '<p class="action-hint">没有提取到可入库的洞察：换一批更聚焦的评论再试。</p>');
    }
    showToast(`已提取 ${insights.length} 个受众洞察`, 'ok');
    opts.onImported?.(res);
  };

  const runUrlFetch = async (): Promise<void> => {
    const sourceUrl = urlEl?.value.trim() || '';
    if (!sourceUrl) { showToast('请先粘贴 B 站、HN 或公开评论/RSS 链接', 'err'); urlEl?.focus(); return; }
    if (fetchUrlBtn) fetchUrlBtn.disabled = true;
    try {
      // 链接拉取由后端按 URL 识别平台（B 站/HN/RSS）；不透传手动粘贴用的 #fb-platform
      //（其默认值 bilibili 会把 HN/RSS 误标为 bilibili）。
      applyImported(await importAudienceFeedback({
        source_url: sourceUrl,
        use_ai: Boolean(aiEl?.checked), persist: persistEl ? persistEl.checked : true,
      }));
    } catch (err) {
      showToast(`链接拉取失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally { if (fetchUrlBtn) fetchUrlBtn.disabled = false; }
  };
  fetchUrlBtn?.addEventListener('click', () => { void runUrlFetch(); });
  urlEl?.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && !ev.isComposing) { ev.preventDefault(); void runUrlFetch(); } });

  if (submitBtn) {
    submitBtn.onclick = async () => {
      const text = textEl?.value.trim() || '';
      if (!text) { showToast('请先粘贴评论或弹幕内容（或选择文件）', 'err'); textEl?.focus(); return; }
      submitBtn.disabled = true;
      try {
        applyImported(await importAudienceFeedback({
          text, format: (fmtEl?.value as FeedbackImportRequest['format']) || 'auto',
          platform: platEl?.value.trim() || 'generic', use_ai: Boolean(aiEl?.checked),
          persist: persistEl ? persistEl.checked : true,
        }));
      } catch (err) {
        showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally { submitBtn.disabled = false; }
    };
  }

  mountFeedbackLoopSection(host, () => textEl?.value || '');
}

// ── `#insight` 选题雷达行「🧺 入篮」增强（实现在 insight_radar_tray，此处 re-export）──
export {
  RADAR_TITLE_MAX,
  buildRadarTrayInput,
  decorateRadarRows,
  enhanceInsightRadar,
  stopInsightRadarObserver,
} from './insight_radar_tray';
