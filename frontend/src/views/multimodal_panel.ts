/**
 * B1-3 懒加载多模态与编审工作流面板客户端（Wave 4 B5 + Wave 5 B6-1/B6-2）。
 *
 * 按需动态导入，绝不进入首屏 `dist/app.js`；所有写端点均显式携带 `confirm: true`
 * （遵循 API 契约 §1.2 全局人审闸门）。
 *
 * 0.9.1 修复（三处与真实后端对齐）：
 *  ① `/api/editorial/latest` 的批注/Slop **嵌在 `editorial` 子对象**里（后端
 *     `editorial_service.load_latest` 形状）——此前面板按顶层读，导致批注永远渲染 0 条、
 *     界面谎报「本轮编审未发现问题」。`normalizeEditorial` 收口两种形态。
 *  ② 编审来源披露：`role_status[role].source ∈ {deterministic, none}`（无 AI 档案时退
 *     规则检查）必须显式写出，「对抗编审已完成」不能覆盖「其实没走模型」。
 *  ③ 静态媒体地址走 `/media/<rel>`（`/api/file` 这个路由从来不存在）。
 */

import { getJSON, isAbortError, postJSON, waitForJob, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { on as sseOn } from '../core/sse';
import type { EditorialAnnotation } from '../editor/annotations';

/**
 * 引用卡单个令牌（100% 对齐 `services/citation_service.py::resolve_article_citations`
 * 的返回形状，Wave B-2 BUG-B2-2 修复）。
 *
 * 此前前端读 `key` / `lines` / `timestamp` / `payload.unresolved`，而后端只发
 * `token` / `line` / `timestamp_s` / `broken_count`——于是徽章显示 `undefined`、
 * 跳转按钮永不渲染、摘录与断链数全部丢失。
 */
export interface ResolvedCitationItem {
  token: string;
  src_id: string;
  span: string | null;
  kind: string;
  line: number;
  col: number;
  resolved: boolean;
  material_id: string | null;
  title: string;
  url: string;
  excerpt: string;
  timestamp_s: number | null;
}

export interface CitationsPayload {
  ok: boolean;
  citations: ResolvedCitationItem[];
  broken_count: number;
}

/** 单角色编审结果（后端 `editorial_service` 记录形状）。 */
export interface RoleStatus {
  status: string;
  source: string;
  count?: number;
  error?: string | null;
}

/** `<stem>.editorial.json` 本体（后端 `load_latest` 的 `editorial` 字段）。 */
export interface EditorialRecord {
  schema_version?: number;
  article?: string;
  body_sha256?: string;
  created_at?: string;
  persona?: string;
  slop_score?: number | null;
  role_status?: Record<string, RoleStatus>;
  annotations?: EditorialAnnotation[];
}

export interface EditorialLatestPayload {
  ok: boolean;
  exists?: boolean;
  stale?: boolean;
  current_body_sha256?: string;
  /** 记录本体（后端现行形态）；缺席时回落到顶层字段（旧形态兼容）。 */
  editorial?: EditorialRecord | null;
  annotations?: EditorialAnnotation[];
  slop_score?: number | null;
  role_status?: Record<string, RoleStatus>;
}

/** 编审记录规范读数：收口 `editorial` 子对象 / 顶层两种形态（0.9.1 D0 修复）。 */
export function normalizeEditorial(payload: EditorialLatestPayload | null | undefined): {
  annotations: EditorialAnnotation[];
  slopScore: number | null;
  roleStatus: Record<string, RoleStatus>;
} {
  const flat = payload ?? null;
  const rec: EditorialRecord | null = flat?.editorial ?? flat;
  const annotations = Array.isArray(rec?.annotations)
    ? rec.annotations
    : Array.isArray(flat?.annotations)
      ? flat.annotations
      : [];
  const rawScore = rec?.slop_score ?? flat?.slop_score;
  return {
    annotations,
    slopScore: typeof rawScore === 'number' ? rawScore : null,
    roleStatus: rec?.role_status ?? flat?.role_status ?? {},
  };
}

export interface EditorialRunSummary {
  /** true = 至少有角色没走对抗模型（规则检查 / 未配置 / 失败）。 */
  degraded: boolean;
  /** 逐角色来源中文清单（如「fact_checker 规则检查 · devils_advocate 未走 AI」）。 */
  label: string;
  /** 可直接显示的一行结论（含降级披露）。 */
  text: string;
}

/** 编审来源披露（0.9.1 D2 修复）：无 AI 档案时后端照实记 `deterministic`/`skipped_no_ai`，界面必须说出来。 */
export function summarizeEditorialRun(
  roleStatus: Record<string, RoleStatus> | undefined,
): EditorialRunSummary {
  const entries = Object.entries(roleStatus ?? {});
  if (entries.length === 0) return { degraded: false, label: '', text: '对抗编审已完成。' };
  const parts = entries.map(([role, st]) => {
    if (st.status === 'failed') return `${role} 失败`;
    if (st.status === 'skipped_no_ai' || st.source === 'none') return `${role} 未走 AI`;
    if (st.source === 'deterministic') return `${role} 规则检查`;
    if (st.source === 'hybrid') return `${role} 混合`;
    return `${role} 模型`;
  });
  const degraded = entries.some(
    ([, st]) =>
      st.status === 'failed' ||
      st.status === 'skipped_no_ai' ||
      st.source === 'none' ||
      st.source === 'deterministic',
  );
  const label = parts.join(' · ');
  return {
    degraded,
    label,
    text: degraded ? `编审完成（未做对抗模型审校：${label}）。` : `对抗编审已完成（${label}）。`,
  };
}

/** root 内相对路径 → `/media/<rel>`（斜杠保留；逐段编码，避免 %2F 争议）。 */
export function mediaUrl(rel: string): string {
  const parts = String(rel)
    .split('/')
    .filter((p) => p.length > 0);
  return `/media/${parts.map((p) => encodeURIComponent(p)).join('/')}`;
}

export interface XhsDeckPayload {
  ok: boolean;
  exists: boolean;
  article: string;
  deck: Record<string, unknown> | null;
  slides: Array<Record<string, unknown>>;
  /** 读面：候选张数 / 单帖上限 / 是否越限（确定性拆卡不截断，越限只提示）。 */
  slide_count?: number;
  slide_hard_max?: number;
  slide_overflow?: boolean;
}

export interface VideoStatusPayload {
  ok: boolean;
  exists?: boolean;
  article?: string;
  storyboard?: Record<string, unknown> | null;
  mp4_exists?: boolean;
  mp4_path?: string | null;
  duration_sec?: number | null;
}

function enc(value: string): string {
  return encodeURIComponent(value);
}

/** GET /api/article/citations?article=<rel> */
export function fetchCitations(
  article: string,
  opts?: RequestOptions,
): Promise<CitationsPayload> {
  return getJSON<CitationsPayload>(`/api/article/citations?article=${enc(article)}`, {
    abortKey: 'article:citations',
    ...opts,
  });
}

/** GET /api/editorial/latest?article=<rel> */
export function fetchEditorialLatest(
  article: string,
  opts?: RequestOptions,
): Promise<EditorialLatestPayload> {
  return getJSON<EditorialLatestPayload>(`/api/editorial/latest?article=${enc(article)}`, {
    abortKey: 'article:editorial-latest',
    ...opts,
  });
}

/** POST /api/action/editorial_review {confirm:true, article, roles?, persona?, material_ids?} */
export async function startEditorialReview(
  article: string,
  params: {
    roles?: string[];
    persona?: string;
    material_ids?: string[];
    wait?: boolean;
  } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  const { wait = false, ...rest } = params;
  const res = await postJSON<Record<string, unknown>>(
    '/api/action/editorial_review',
    { confirm: true, article, ...rest },
    opts,
  );
  if (wait && typeof res.job_id === 'string') {
    return waitForJob(res.job_id);
  }
  return res;
}

/** POST /api/editorial/resolve {confirm:true, article, id, resolution} */
export function resolveEditorialAnnotation(
  article: string,
  id: string,
  resolution: 'accepted' | 'rejected' | 'dismissed' | 'open',
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/editorial/resolve',
    { confirm: true, article, id, resolution },
    opts,
  );
}

/** GET /api/xhs_deck?article=<rel> */
export function fetchXhsDeck(
  article: string,
  opts?: RequestOptions,
): Promise<XhsDeckPayload> {
  return getJSON<XhsDeckPayload>(`/api/xhs_deck?article=${enc(article)}`, {
    abortKey: 'article:xhs-deck',
    ...opts,
  });
}

/** POST /api/xhs_deck/build {confirm:true, article, mode?, theme?, ratio?, brand?, slides?} */
export function buildXhsDeck(
  article: string,
  params: {
    mode?: 'deterministic' | 'ai';
    theme?: string;
    ratio?: string;
    brand?: Record<string, unknown>;
    slides?: Array<Record<string, unknown>>;
  } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/xhs_deck/build',
    { confirm: true, article, ...params },
    opts,
  );
}

/** POST /api/xhs_deck/render {confirm:true, article, theme?, ratio?} */
export async function renderXhsDeck(
  article: string,
  params: { theme?: string; ratio?: string; wait?: boolean } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  const { wait = false, ...rest } = params;
  const res = await postJSON<Record<string, unknown>>(
    '/api/xhs_deck/render',
    { confirm: true, article, ...rest },
    opts,
  );
  if (wait && typeof res.job_id === 'string') {
    return waitForJob(res.job_id);
  }
  return res;
}

/** POST /api/xhs_deck/render_slide {confirm:true, article, slide_id, ...} */
export function renderXhsSlide(
  article: string,
  slideId: string,
  params: Record<string, unknown> = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/xhs_deck/render_slide',
    { confirm: true, article, slide_id: slideId, ...params },
    opts,
  );
}

/** GET /api/video/status?article=<rel> */
export function fetchVideoStatus(
  article: string,
  opts?: RequestOptions,
): Promise<VideoStatusPayload> {
  return getJSON<VideoStatusPayload>(`/api/video/status?article=${enc(article)}`, {
    abortKey: 'article:video-status',
    ...opts,
  });
}

/** POST /api/action/video_render {confirm:true, article, ratio?, theme?, voice?, rate?} */
export async function startVideoRender(
  article: string,
  params: {
    ratio?: '16:9' | '9:16';
    theme?: string;
    voice?: string;
    rate?: string;
    wait?: boolean;
  } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  const { wait = false, ...rest } = params;
  const res = await postJSON<Record<string, unknown>>(
    '/api/action/video_render',
    { confirm: true, article, ...rest },
    opts,
  );
  if (wait && typeof res.job_id === 'string') {
    return waitForJob(res.job_id);
  }
  return res;
}

/** POST /api/video/attach {confirm:true, article, ...} */
export function attachVideoToArticle(
  article: string,
  params: Record<string, unknown> = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/video/attach',
    { confirm: true, article, ...params },
    opts,
  );
}

/** `mm:ss`（视频时间戳；`timestamp_s` 非法/null 时返回空串）。纯函数，vitest 可锁。 */
export function fmtTs(sec: number | null | undefined): string {
  if (typeof sec !== 'number' || !Number.isFinite(sec) || sec < 0) return '';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

/**
 * 引用卡列表 HTML（纯函数：`CitationsPayload` → 字符串；DOM 赋值在 renderCitations）。
 * 逐条消费后端 `resolve_article_citations` 的真实字段（token/span/title/url/excerpt/
 * `timestamp_s`/line/resolved/src_id），跳转按钮的真实行号来自 `c.line`（此前读错字段
 * 恒为 0 → 按钮永不渲染，BUG-B2-2）。
 */
export function citationsHtml(payload: CitationsPayload): string {
  const items = Array.isArray(payload.citations) ? payload.citations : [];
  const broken = typeof payload.broken_count === 'number' ? payload.broken_count : 0;
  const brokenHtml = broken > 0
    ? `<p class="badge warn">未解析引用 ${broken} 条（正文令牌在 frontmatter.sources 与素材库中都找不到）</p>`
    : '';
  return brokenHtml +
    (items.length
      ? items
          .map((c) => {
            const ts = fmtTs(c.timestamp_s);
            const span = c.span ? `<code>#${escHtml(c.span)}</code>` : '';
            const excerpt = c.excerpt
              ? `<div class="action-hint">${escHtml(c.excerpt)}</div>`
              : '';
            const safeUrl = /^https?:\/\//i.test(String(c.url ?? '').trim()) ? String(c.url).trim() : '';
            const link = safeUrl
              ? `<a class="badge" href="${escHtml(safeUrl)}" target="_blank" rel="noopener noreferrer">外链</a>`
              : '';
            return `<div class="annot-row">
                <div class="annot-meta">
                  <span class="badge ${c.resolved ? 'pass' : 'warn'}">${escHtml(c.token)}</span>
                  ${span}
                  <b>${escHtml(c.title || c.src_id)}</b>
                  ${ts ? `<span class="badge queued">${escHtml(ts)}</span>` : ''}
                  ${c.line > 0 ? `<span class="muted">第 ${c.line} 行</span>` : ''}
                  ${link}
                  ${c.line > 0 ? `<button class="btn btn-ghost" type="button" data-ed-jump="${c.line}" style="margin-left:auto">跳转第 ${c.line} 行</button>` : ''}
                </div>
                ${excerpt}
              </div>`;
          })
          .join('')
      : '<p class="action-hint">正文暂无 [@src_id] / [@vid_id#mm:ss] 引用。</p>');
}

export interface EditorialPanelOptions {
  onJumpLine?: (line: number) => void;
  onApplyAnnotation?: (ann: EditorialAnnotation) => Promise<void> | void;
}

/**
 * 在 `#panel-editorial` 挂载对抗式编审委员会与引用卡检视器。
 */
export function mountEditorialPanel(
  host: HTMLElement | null,
  articlePath: string,
  opts: EditorialPanelOptions = {},
): () => void {
  if (!host || !articlePath) return () => {};
  let disposed = false;
  let unsubSse: Array<() => void> = [];

  host.innerHTML = `
    <div class="action-group" id="ed-board-group">
      <div class="action-row">
        <h3 class="action-title">编审委员会</h3>
        <span class="badge queued" id="ed-board-slop" hidden></span>
        <button class="btn btn-primary" id="ed-board-run" type="button" style="margin-left:auto">发起对抗编审</button>
      </div>
      <p class="action-hint" id="ed-board-status">三角色并行审校（结构/事实/读者视角），输出可裁决批注与 Slop 评分。</p>
      <div id="ed-board-list"></div>
    </div>
    <div class="action-group" id="ed-cite-group">
      <div class="action-row">
        <h3 class="action-title">引用卡</h3>
        <button class="btn btn-ghost" id="ed-cite-refresh" type="button" style="margin-left:auto">刷新</button>
      </div>
      <div id="ed-cite-list"><p class="action-hint">加载中…</p></div>
    </div>
  `;

  const runBtn = host.querySelector<HTMLButtonElement>('#ed-board-run');
  const statusEl = host.querySelector<HTMLElement>('#ed-board-status');
  const slopEl = host.querySelector<HTMLElement>('#ed-board-slop');
  const listEl = host.querySelector<HTMLElement>('#ed-board-list');
  const citeListEl = host.querySelector<HTMLElement>('#ed-cite-list');
  const citeRefreshBtn = host.querySelector<HTMLButtonElement>('#ed-cite-refresh');

  let latestAnnotations: EditorialAnnotation[] = [];

  const renderAnnotations = (payload: EditorialLatestPayload) => {
    if (disposed || !listEl || !slopEl || !statusEl) return;
    const { annotations: anns, slopScore, roleStatus } = normalizeEditorial(payload);
    latestAnnotations = anns;
    if (slopScore !== null) {
      slopEl.hidden = false;
      slopEl.textContent = `Slop ${slopScore}`;
      slopEl.className = `badge ${slopScore >= 60 ? 'fail' : slopScore >= 30 ? 'warn' : 'pass'}`;
    } else {
      slopEl.hidden = true;
    }
    const provenance = summarizeEditorialRun(roleStatus);
    const provHtml =
      Object.keys(roleStatus).length > 0
        ? `<p class="${provenance.degraded ? 'badge warn' : 'action-hint'}" role="status">编审来源：${escHtml(provenance.label)}</p>`
        : '';
    if (!payload.exists && anns.length === 0) {
      listEl.innerHTML =
        provHtml + '<p class="action-hint">暂无编审记录，点击「发起对抗编审」开始。</p>';
      return;
    }
    const staleHtml = payload.stale
      ? '<p class="badge warn" role="status">正文已修改，当前编审结果可能过期</p>'
      : '';
    const emptyHtml = provenance.degraded
      ? '<p class="action-hint">本轮未产出批注（未做对抗模型审校——来源见上）。</p>'
      : '<p class="action-hint">本轮编审未发现问题。</p>';
    listEl.innerHTML =
      provHtml +
      staleHtml +
      (anns.length
        ? anns
            .map((a, idx) => {
              const resState = String(a.resolution ?? 'open');
              const lineLabel =
                a.line_start === a.line_end
                  ? `第 ${a.line_start} 行`
                  : `第 ${a.line_start}–${a.line_end} 行`;
              const repl = a.suggested_replacement
                ? `<div class="action-hint">建议改写：<code>${escHtml(a.suggested_replacement)}</code></div>`
                : '';
              return `<div class="annot-row" data-ed-idx="${idx}">
                <div class="annot-meta">
                  <span class="badge">${escHtml(a.role || 'reviewer')}</span>
                  <b>${escHtml(lineLabel)}</b>
                  <span class="badge ${resState === 'accepted' ? 'pass' : resState === 'rejected' ? 'fail' : 'queued'}">${escHtml(resState)}</span>
                </div>
                <div>${escHtml(a.comment)}</div>
                ${repl}
                <div class="annot-ops">
                  ${a.line_start ? `<button class="btn btn-ghost" type="button" data-ed-jump="${a.line_start}">定位</button>` : ''}
                  ${a.suggested_replacement ? `<button class="btn btn-primary" type="button" data-ed-apply="${escHtml(a.id)}">应用建议</button>` : ''}
                  <button class="btn" type="button" data-ed-res="accepted" data-ed-id="${escHtml(a.id)}">采纳</button>
                  <button class="btn" type="button" data-ed-res="rejected" data-ed-id="${escHtml(a.id)}">拒绝</button>
                  <button class="btn btn-ghost" type="button" data-ed-res="dismissed" data-ed-id="${escHtml(a.id)}">忽略</button>
                </div>
              </div>`;
            })
            .join('')
        : emptyHtml);
  };

  const renderCitations = (payload: CitationsPayload) => {
    if (disposed || !citeListEl) return;
    citeListEl.innerHTML = citationsHtml(payload);
  };

  const refresh = async (): Promise<EditorialLatestPayload | null> => {
    try {
      const [ed, cites] = await Promise.all([
        fetchEditorialLatest(articlePath),
        fetchCitations(articlePath),
      ]);
      renderAnnotations(ed);
      renderCitations(cites);
      return ed;
    } catch (err) {
      if (isAbortError(err)) return null; // 竞态：已被更新的请求取代，不是失败
      if (!disposed && statusEl) {
        statusEl.textContent = `加载失败：${err instanceof Error ? err.message : String(err)}`;
      }
      return null;
    }
  };

  if (runBtn) {
    runBtn.onclick = async () => {
      runBtn.disabled = true;
      if (statusEl) statusEl.textContent = '正在执行三角色对抗编审…';
      try {
        await startEditorialReview(articlePath, { wait: true });
        if (!disposed) {
          const ed = await refresh();
          // 结论随来源走：无 AI 档案时后端退规则检查（source=deterministic /
          // skipped_no_ai），界面不许把它说成「对抗编审已完成」。
          const summary = summarizeEditorialRun(normalizeEditorial(ed).roleStatus);
          if (statusEl) statusEl.textContent = summary.text;
          showToast(summary.text, summary.degraded ? 'info' : 'ok');
        }
      } catch (err) {
        if (!disposed) {
          const msg = err instanceof Error ? err.message : String(err);
          if (statusEl) statusEl.textContent = `编审失败：${msg}`;
          showToast(`编审失败：${msg}`, 'err');
        }
      } finally {
        if (!disposed) runBtn.disabled = false;
      }
    };
  }

  if (citeRefreshBtn) {
    citeRefreshBtn.onclick = () => {
      void fetchCitations(articlePath).then(renderCitations).catch(() => {});
    };
  }

  host.onclick = async (e) => {
    const target = e.target as HTMLElement | null;
    if (!target) return;
    const jumpBtn = target.closest<HTMLElement>('[data-ed-jump]');
    if (jumpBtn && opts.onJumpLine) {
      const ln = Number(jumpBtn.getAttribute('data-ed-jump') || 0);
      if (ln > 0) opts.onJumpLine(ln);
      return;
    }
    const resBtn = target.closest<HTMLButtonElement>('[data-ed-res]');
    if (resBtn) {
      const id = resBtn.getAttribute('data-ed-id') || '';
      const resolution = resBtn.getAttribute('data-ed-res') as 'accepted' | 'rejected' | 'dismissed';
      resBtn.disabled = true;
      try {
        await resolveEditorialAnnotation(articlePath, id, resolution);
        await refresh();
      } catch (err) {
        showToast(`裁决失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        resBtn.disabled = false;
      }
      return;
    }
    const applyBtn = target.closest<HTMLButtonElement>('[data-ed-apply]');
    if (applyBtn && opts.onApplyAnnotation) {
      const id = applyBtn.getAttribute('data-ed-apply') || '';
      const ann = latestAnnotations.find((a) => a.id === id);
      if (ann) {
        applyBtn.disabled = true;
        try {
          await opts.onApplyAnnotation(ann);
          showToast('已应用编审建议', 'ok');
        } catch (err) {
          showToast(`应用失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        } finally {
          applyBtn.disabled = false;
        }
      }
    }
  };

  unsubSse.push(
    sseOn('editorial.reviewer_done', (data) => {
      if (disposed || String(data.article ?? '') !== articlePath) return;
      if (statusEl) statusEl.textContent = `角色 ${String(data.role ?? '')} 审校完成…`;
    }),
    sseOn('editorial.done', (data) => {
      if (disposed || String(data.article ?? '') !== articlePath) return;
      void refresh();
    }),
  );

  void refresh();

  return () => {
    disposed = true;
    for (const u of unsubSse) u();
    unsubSse = [];
  };
}

/**
 * 在 `#panel-multimodal` 挂载小红书 3:4 多页图卡 Deck 与确定性讲解视频面板。
 */
export function mountMultimodalPanel(
  host: HTMLElement | null,
  articlePath: string,
): () => void {
  if (!host || !articlePath) return () => {};
  let disposed = false;

  host.innerHTML = `
    <div class="action-group" id="mm-xhs-group">
      <div class="action-row">
        <h3 class="action-title">小红书 3:4 图卡 Deck</h3>
        <select class="input" id="mm-xhs-mode" aria-label="生成模式" style="width:auto">
          <option value="deterministic">确定性拆卡</option>
          <option value="ai">AI 拆卡</option>
        </select>
        <select class="input" id="mm-xhs-theme" aria-label="视觉主题" style="width:auto">
          <option value="lapis">lapis</option>
          <option value="warm">warm</option>
          <option value="ink">ink</option>
        </select>
      </div>
      <div class="action-row" style="margin-top:8px">
        <button class="btn" id="mm-xhs-build" type="button">生成/重建大纲</button>
        <button class="btn btn-primary" id="mm-xhs-render" type="button">批量渲染 3:4 图卡</button>
      </div>
      <p class="action-hint" id="mm-xhs-status">读取中…</p>
      <div id="mm-xhs-slides" class="vgrid"></div>
    </div>
    <div class="action-group" id="mm-video-group">
      <div class="action-row">
        <h3 class="action-title">确定性讲解视频</h3>
        <select class="input" id="mm-vid-ratio" aria-label="视频画幅" style="width:auto">
          <option value="16:9">16:9 横屏</option>
          <option value="9:16">9:16 竖屏</option>
        </select>
        <select class="input" id="mm-vid-theme" aria-label="视频主题" style="width:auto">
          <option value="lapis">lapis</option>
          <option value="warm">warm</option>
          <option value="ink">ink</option>
        </select>
      </div>
      <div class="action-row" style="margin-top:8px">
        <button class="btn btn-primary" id="mm-vid-render" type="button">合成讲解视频</button>
        <button class="btn" id="mm-vid-attach" type="button" hidden>绑定到文章 (frontmatter.media)</button>
      </div>
      <p class="action-hint" id="mm-vid-status">读取中…</p>
      <div id="mm-vid-preview"></div>
    </div>
  `;

  const xhsStatus = host.querySelector<HTMLElement>('#mm-xhs-status');
  const xhsSlides = host.querySelector<HTMLElement>('#mm-xhs-slides');
  const xhsMode = host.querySelector<HTMLSelectElement>('#mm-xhs-mode');
  const xhsTheme = host.querySelector<HTMLSelectElement>('#mm-xhs-theme');
  const xhsBuildBtn = host.querySelector<HTMLButtonElement>('#mm-xhs-build');
  const xhsRenderBtn = host.querySelector<HTMLButtonElement>('#mm-xhs-render');

  const vidStatus = host.querySelector<HTMLElement>('#mm-vid-status');
  const vidPreview = host.querySelector<HTMLElement>('#mm-vid-preview');
  const vidRatio = host.querySelector<HTMLSelectElement>('#mm-vid-ratio');
  const vidTheme = host.querySelector<HTMLSelectElement>('#mm-vid-theme');
  const vidRenderBtn = host.querySelector<HTMLButtonElement>('#mm-vid-render');
  const vidAttachBtn = host.querySelector<HTMLButtonElement>('#mm-vid-attach');

  const renderXhs = (payload: XhsDeckPayload) => {
    if (disposed || !xhsStatus || !xhsSlides) return;
    if (!payload.exists && (!payload.slides || !payload.slides.length)) {
      xhsStatus.textContent = '尚未生成图卡大纲，点击「生成/重建大纲」。';
      xhsSlides.innerHTML = '';
      return;
    }
    const slides = Array.isArray(payload.slides) ? payload.slides : [];
    const capped =
      payload.slide_overflow === true ||
      (typeof payload.slide_hard_max === 'number' && slides.length > payload.slide_hard_max);
    const capHint = capped
      ? ` · ⚠ 超小红书单帖上限（${payload.slide_hard_max ?? 18} 张），导出前请精选`
      : '';
    xhsStatus.textContent = `共 ${slides.length} 张图卡（比例 3:4）${capHint}`;
    xhsStatus.classList.toggle('badge', capped);
    xhsStatus.classList.toggle('warn', capped);
    xhsSlides.innerHTML = slides
      .map((s) => {
        const sid = String(s.slide_id ?? '');
        const title = String(s.title ?? sid);
        const pngUrl = typeof s.png_url === 'string' ? s.png_url : '';
        const overflow = Boolean(s.overflow_warn);
        return `<div class="annot-row">
          <div class="annot-meta">
            <b>${escHtml(title)}</b>
            ${overflow ? '<span class="badge warn">字数溢出</span>' : ''}
            <button class="btn btn-ghost" type="button" data-xhs-slide="${escHtml(sid)}" style="margin-left:auto">重绘单卡</button>
          </div>
          ${pngUrl ? `<img src="${escHtml(pngUrl)}" alt="${escHtml(title)}" style="max-width:180px;border-radius:6px;margin-top:6px">` : '<p class="action-hint">尚未渲染 PNG</p>'}
        </div>`;
      })
      .join('');
  };

  const renderVideo = (payload: VideoStatusPayload) => {
    if (disposed || !vidStatus || !vidPreview || !vidAttachBtn) return;
    const mp4Exists = Boolean(payload.mp4_exists);
    vidAttachBtn.hidden = !mp4Exists;
    if (!payload.exists && !mp4Exists) {
      vidStatus.textContent = '尚未生成讲解视频，点击「合成讲解视频」开始。';
      vidPreview.innerHTML = '';
      return;
    }
    const dur = typeof payload.duration_sec === 'number' ? `${payload.duration_sec.toFixed(1)}s` : '';
    vidStatus.textContent = mp4Exists
      ? `视频已生成 ${dur ? `· 时长 ${dur}` : ''}`
      : '已存在分镜，尚未合成 MP4。';
    if (mp4Exists && payload.mp4_path) {
      const url = mediaUrl(payload.mp4_path);
      vidPreview.innerHTML = `<video controls preload="metadata" src="${escHtml(url)}" style="width:100%;max-width:420px;border-radius:8px;margin-top:8px"></video>`;
    } else {
      vidPreview.innerHTML = '';
    }
  };

  const refresh = async () => {
    try {
      const [deck, vid] = await Promise.all([
        fetchXhsDeck(articlePath),
        fetchVideoStatus(articlePath),
      ]);
      renderXhs(deck);
      renderVideo(vid);
    } catch (err) {
      if (isAbortError(err)) return; // 竞态：被更新的请求取代，不是失败
      const msg = err instanceof Error ? err.message : String(err);
      if (!disposed && xhsStatus) xhsStatus.textContent = `加载失败：${msg}`;
    }
  };

  if (xhsBuildBtn) {
    xhsBuildBtn.onclick = async () => {
      xhsBuildBtn.disabled = true;
      try {
        const res = await buildXhsDeck(articlePath, {
          mode: (xhsMode?.value as 'deterministic' | 'ai') || 'deterministic',
          theme: xhsTheme?.value || 'lapis',
        });
        renderXhs({
          ok: true,
          exists: true,
          article: articlePath,
          deck: (res.deck as Record<string, unknown>) ?? null,
          slides: Array.isArray(res.slides) ? (res.slides as Array<Record<string, unknown>>) : [],
          slide_count: typeof res.slide_count === 'number' ? res.slide_count : undefined,
          slide_hard_max: typeof res.slide_hard_max === 'number' ? res.slide_hard_max : undefined,
          slide_overflow: res.slide_overflow === true,
        });
        showToast('图卡大纲已生成', 'ok');
      } catch (err) {
        showToast(`生成大纲失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) xhsBuildBtn.disabled = false;
      }
    };
  }

  if (xhsRenderBtn) {
    xhsRenderBtn.onclick = async () => {
      xhsRenderBtn.disabled = true;
      if (xhsStatus) xhsStatus.textContent = '正在批量渲染 3:4 图卡…';
      try {
        await renderXhsDeck(articlePath, { theme: xhsTheme?.value || 'lapis', wait: true });
        showToast('图卡批量渲染完成', 'ok');
        await refresh();
      } catch (err) {
        showToast(`渲染失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) xhsRenderBtn.disabled = false;
      }
    };
  }

  if (xhsSlides) {
    xhsSlides.onclick = async (e) => {
      const btn = (e.target as HTMLElement | null)?.closest<HTMLButtonElement>('[data-xhs-slide]');
      if (!btn) return;
      const sid = btn.getAttribute('data-xhs-slide') || '';
      btn.disabled = true;
      try {
        await renderXhsSlide(articlePath, sid);
        showToast(`单卡 ${sid} 重绘完成`, 'ok');
        await refresh();
      } catch (err) {
        showToast(`重绘失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) btn.disabled = false;
      }
    };
  }

  if (vidRenderBtn) {
    vidRenderBtn.onclick = async () => {
      vidRenderBtn.disabled = true;
      if (vidStatus) vidStatus.textContent = '正在合成讲解视频（TTS + 帧渲染 + FFmpeg）…';
      try {
        await startVideoRender(articlePath, {
          ratio: (vidRatio?.value as '16:9' | '9:16') || '16:9',
          theme: vidTheme?.value || 'lapis',
          wait: true,
        });
        showToast('讲解视频合成完成', 'ok');
        await refresh();
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        if (vidStatus) vidStatus.textContent = `合成失败：${msg}`;
        showToast(`合成失败：${msg}`, 'err');
      } finally {
        if (!disposed) vidRenderBtn.disabled = false;
      }
    };
  }

  if (vidAttachBtn) {
    vidAttachBtn.onclick = async () => {
      vidAttachBtn.disabled = true;
      try {
        await attachVideoToArticle(articlePath, { add_chapters: true });
        showToast('已绑定视频到文章 frontmatter.media', 'ok');
      } catch (err) {
        showToast(`绑定失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) vidAttachBtn.disabled = false;
      }
    };
  }

  void refresh();

  return () => {
    disposed = true;
  };
}
