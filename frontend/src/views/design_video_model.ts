/**
 * B3-S4 讲解视频工作台的「视图模型 + 请求面」层（正典=WaveB3 设计 2026-12-07 §3.5.3-4）。
 *
 * 为什么独立成块：`design_video_panel.ts` 背控制条/试片区/分镜表/双出口的 DOM 与编排
 * （守单文件 ≤400 行硬红线，总览 §四.2）。本块只有纯函数与只读/写请求面，零 DOM 结构。
 *
 * 硬性口径（实测 2026-12-08 对齐后端）：
 *  - 合成 `POST /api/action/video_render` 返回 `{ok, job_id}`（`studio/handlers/platform._submit`），
 *    终态结果在 `job.result`（output/storyboard/srt/ratio/renderer/slides_count/cues_count/
 *    unmapped_count/duration_s/bytes）。**请求体不含 attach**——合成完成绝不改正文。
 *  - 绑定 `POST /api/video/attach {confirm, article, add_chapters}`（`video_service.attach_video`）。
 *  - 导出 `GET /api/video/export?article=<rel>&include_mp4=0|1`（服务端 `video/export` 只读流）。
 *  - `GET /api/video/status` 无 `duration_sec`（那是 `/api/video/status` 的旧面板假设），
 *    时长取 `storyboard.total_duration_s`。
 */
import { getJSON, postJSON, type RequestOptions } from '../core/api';
import { DEFAULT_VOICE, VOICE_OPTIONS } from './book_audiobook';

export type VideoRatio = '16:9' | '9:16';
export type VideoRenderMode = 'pillow' | 'html_motion';
export type VideoTransition = 'none' | 'fade' | 'crossfade';

export const VIDEO_RATIO_OPTIONS: ReadonlyArray<{ value: VideoRatio; label: string }> = Object.freeze([
  { value: '16:9', label: '16:9 横屏' },
  { value: '9:16', label: '9:16 竖屏' },
]);

export const VIDEO_RENDER_MODE_OPTIONS: ReadonlyArray<{ value: VideoRenderMode; label: string }> = Object.freeze([
  { value: 'pillow', label: '静态快渲 (Pillow)' },
  { value: 'html_motion', label: 'HTML 动效 (Beta)' },
]);

export const VIDEO_TRANSITION_OPTIONS: ReadonlyArray<{ value: VideoTransition; label: string }> = Object.freeze([
  { value: 'none', label: '无转场 (直切)' },
  { value: 'fade', label: '淡入淡出 (fade)' },
  { value: 'crossfade', label: '叠化转场 (crossfade)' },
]);

/** 内置主题五套（`core/content/themes_data/*.yaml` 实测；`load_theme` 缺席即抛，故不收任意串）。 */
export const VIDEO_THEMES: readonly string[] = Object.freeze(['lapis', 'mint', 'ember', 'phycat', 'default']);
export const DEFAULT_VIDEO_THEME = 'lapis';
export const DEFAULT_VIDEO_RATIO: VideoRatio = '16:9';
export const DEFAULT_VIDEO_RENDER_MODE: VideoRenderMode = 'pillow';
/** 轻量包默认不含成品 MP4（服务端 include_mp4=1 时还要 ≤150MB 才收）。 */
export const DEFAULT_INCLUDE_MP4 = false;
export const SPEECH_PREVIEW_MAX = 80;

export const normalizeVideoRatio = (v: unknown): VideoRatio => (v === '9:16' ? '9:16' : DEFAULT_VIDEO_RATIO);

export const normalizeVideoRenderMode = (v: unknown): VideoRenderMode =>
  (v === 'html_motion' ? 'html_motion' : DEFAULT_VIDEO_RENDER_MODE);

export const normalizeVideoTheme = (v: unknown): string => {
  const t = String(v ?? '').trim();
  return VIDEO_THEMES.includes(t) ? t : DEFAULT_VIDEO_THEME;
};

export const normalizeVideoVoice = (v: unknown): string => {
  const name = String(v ?? '').trim();
  return VOICE_OPTIONS.some((o) => o.value === name) ? name : DEFAULT_VOICE;
};

export interface VideoChapter { t: number; ts: string; label: string; slideId: string }
export interface VideoSlideRow {
  slideId: string; index: number; kind: string; title: string;
  startS: number; durationS: number; speech: string; overflowWarn: boolean;
}
export interface VideoUnmappedRow { type: string; section: string; summary: string; reason: string }

/** `GET /api/video/status` 的归一视图（缺字段各自兜底，脏行丢弃——不画假数据）。 */
export interface VideoStatusView {
  exists: boolean; mp4Exists: boolean; mp4Path: string; article: string;
  srtExists: boolean; scriptExists: boolean; unmappedExists: boolean; attached: boolean;
  durationS: number; renderer: string; ratio: string; theme: string;
  chapters: VideoChapter[]; slides: VideoSlideRow[]; unmapped: VideoUnmappedRow[];
  overflowCount: number;
}

const asStr = (v: unknown): string => (typeof v === 'string' ? v.trim() : '');
const asNum = (v: unknown, fallback = 0): number =>
  typeof v === 'number' && Number.isFinite(v) ? v : fallback;
const asBool = (v: unknown): boolean => v === true;

/** `00:12` / `1:02:03`（章节按钮与状态条共用；负数按 0）。 */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
  return `${h > 0 ? `${h}:` : ''}${mm}:${String(s).padStart(2, '0')}`;
}

const oneLine = (v: unknown, max = SPEECH_PREVIEW_MAX): string =>
  asStr(v).replace(/\s+/g, ' ').slice(0, max);

/** 读面 → 视图模型（`storyboard` 可为 null；三组列表非数组即空）。 */
export function parseVideoStatus(payload: unknown): VideoStatusView {
  const p = (payload && typeof payload === 'object' ? payload : {}) as Record<string, unknown>;
  const sb = (p.storyboard && typeof p.storyboard === 'object' ? p.storyboard : {}) as Record<string, unknown>;
  const chapters: VideoChapter[] = [];
  if (Array.isArray(sb.chapters)) {
    for (const row of sb.chapters) {
      if (!row || typeof row !== 'object') continue;
      const c = row as Record<string, unknown>;
      const t = Math.max(0, asNum(c.t));
      chapters.push({ t, ts: asStr(c.ts) || formatClock(t), label: oneLine(c.label, 48), slideId: asStr(c.slide_id) });
    }
  }
  const slides: VideoSlideRow[] = [];
  if (Array.isArray(sb.slides)) {
    for (const row of sb.slides) {
      if (!row || typeof row !== 'object') continue;
      const s = row as Record<string, unknown>;
      const slideId = asStr(s.slide_id);
      if (!slideId) continue;
      slides.push({
        slideId, index: asNum(s.index), kind: asStr(s.kind) || 'content',
        title: oneLine(s.title, 60) || slideId,
        startS: asNum(s.start_s), durationS: asNum(s.duration_s),
        speech: oneLine(s.speech_text), overflowWarn: asBool(s.overflow_warn),
      });
    }
  }
  const unmapped: VideoUnmappedRow[] = [];
  if (Array.isArray(sb.unmapped)) {
    for (const row of sb.unmapped) {
      if (!row || typeof row !== 'object') continue;
      const u = row as Record<string, unknown>;
      unmapped.push({
        type: asStr(u.type) || 'block', section: oneLine(u.section, 40),
        summary: oneLine(u.summary, 60), reason: oneLine(u.reason, 80),
      });
    }
  }
  return {
    exists: asBool(p.exists), mp4Exists: asBool(p.mp4_exists), mp4Path: asStr(p.mp4_path),
    article: asStr(p.article), srtExists: asBool(p.srt_exists),
    scriptExists: asBool(p.script_exists), unmappedExists: asBool(p.unmapped_exists),
    attached: asBool(p.attached), durationS: asNum(sb.total_duration_s),
    renderer: asStr(sb.renderer), ratio: asStr(sb.ratio), theme: asStr(sb.theme),
    chapters, slides, unmapped, overflowCount: slides.filter((s) => s.overflowWarn).length,
  };
}

const RENDERER_LABELS: Record<string, string> = {
  pillow_fallback: 'Pillow 静态渲染',
  pillow: 'Pillow 静态渲染',
  playwright: 'Playwright 静态渲染',
  html_motion: 'HTML 动效渲染',
};

/** 状态条一句话（空态 / 仅有分镜 / 已出 MP4 × 是否已绑定）。 */
export function videoStatusSummary(v: VideoStatusView): string {
  if (!v.mp4Exists && !v.exists) {
    return '尚未生成讲解视频：选好画幅/主题/声线后点「🎬 合成讲解视频」。';
  }
  const n = v.slides.length;
  const dur = v.durationS > 0 ? ` · 约 ${formatClock(v.durationS)}` : '';
  if (!v.mp4Exists) {
    return `已生成分镜（${n} 卡${dur}），尚未合成 MP4：点「🎬 合成讲解视频」。`;
  }
  const rLabel = v.renderer ? (RENDERER_LABELS[v.renderer] || v.renderer) : '';
  const head = `MP4 已生成（${n} 卡${dur}${rLabel ? ` · ${rLabel}` : ''}）`;
  return v.attached ? `${head} · 已绑定至 frontmatter.media` : `${head} · 尚未绑定（点「📌 设为文章视频」）`;
}

/** 章节跳转目标秒（钳位到视频时长；非法一律 0）。 */
export function chapterJumpTarget(ch: { t?: unknown } | null | undefined, durationS: number): number {
  const t = Number(ch?.t);
  const max = Number.isFinite(durationS) && durationS > 0 ? durationS : 0;
  if (!Number.isFinite(t) || t < 0) return 0;
  return max > 0 ? Math.min(t, max) : Math.floor(t);
}

export interface VideoRenderParams {
  ratio?: unknown;
  theme?: unknown;
  voice?: unknown;
  renderMode?: unknown;
  transition?: unknown;
  bgmPath?: unknown;
  bgmVolumeDb?: unknown;
  bgmDucking?: unknown;
}

export interface VideoRenderRequestPayload {
  confirm: true;
  article: string;
  ratio: VideoRatio;
  theme: string;
  voice: string;
  render_mode?: VideoRenderMode;
  transition?: VideoTransition;
  bgm_path?: string;
  bgm_volume_db?: number;
  bgm_ducking?: boolean;
}

export const normalizeVideoTransition = (v: unknown): VideoTransition => {
  const t = String(v ?? '').trim().toLowerCase();
  if (t === 'fade' || t === 'crossfade') return t;
  return 'none';
};

/**
 * 合成请求载荷：默认五键（兼容旧契约，不含 `attach`/`write_back`/`media`）；
 * 选用 `html_motion`、转场或 BGM 参数时按需附带。
 */
export function buildRenderRequest(
  article: string,
  params: VideoRenderParams = {},
): VideoRenderRequestPayload {
  const rel = asStr(article);
  if (!rel) throw new Error('先选择文章');
  const mode = normalizeVideoRenderMode(params.renderMode);
  const req: VideoRenderRequestPayload = {
    confirm: true,
    article: rel,
    ratio: normalizeVideoRatio(params.ratio),
    theme: normalizeVideoTheme(params.theme),
    voice: normalizeVideoVoice(params.voice),
  };
  if (mode === 'html_motion') req.render_mode = mode;
  const trans = normalizeVideoTransition(params.transition);
  if (trans !== 'none') req.transition = trans;
  const bgm = asStr(params.bgmPath);
  if (bgm) {
    req.bgm_path = bgm;
    const db = Number(params.bgmVolumeDb);
    if (Number.isFinite(db)) req.bgm_volume_db = Math.max(-40, Math.min(0, db));
    if (params.bgmDucking !== undefined) req.bgm_ducking = Boolean(params.bgmDucking);
  }
  return req;
}

/** 绑定请求（用户确认后才会发出；`add_chapters` 写回章节时间点锚）。 */
export function buildAttachRequest(
  article: string,
  addChapters = true,
): { confirm: true; article: string; add_chapters: boolean } {
  const rel = asStr(article);
  if (!rel) throw new Error('先选择文章');
  return { confirm: true, article: rel, add_chapters: addChapters !== false };
}

/** 轻量包下载 URL（GET 只读流；`include_mp4` 默认 0）。 */
export function videoExportPath(article: string, includeMp4 = DEFAULT_INCLUDE_MP4): string {
  const rel = asStr(article);
  if (!rel) throw new Error('先选择文章');
  return `/api/video/export?article=${encodeURIComponent(rel)}&include_mp4=${includeMp4 ? 1 : 0}`;
}

/** job 终态 → 一句中文（失败原因直接透出，不吞）。 */
export function videoJobSummary(job: unknown): { ok: boolean; text: string } {
  const j = (job && typeof job === 'object' ? job : {}) as Record<string, unknown>;
  if (String(j.status ?? '') === 'failed') {
    return { ok: false, text: `视频合成失败：${asStr(j.error) || '未知原因'}` };
  }
  const result = (j.result && typeof j.result === 'object' ? j.result : {}) as Record<string, unknown>;
  const dur = asNum(result.duration_s);
  const n = asNum(result.slides_count);
  const unmapped = asNum(result.unmapped_count);
  const bits = [n ? `${n} 卡` : '', dur > 0 ? `时长 ${formatClock(dur)}` : '', unmapped ? `${unmapped} 条未进片` : ''];
  return { ok: true, text: `视频合成完成（${bits.filter(Boolean).join(' · ') || '产物已落盘'}）。` };
}

/** `video.done` 事件的 `article` 与当前文章是否同一篇（rel 或裸文件名都算命中）。 */
export function sameArticle(eventArticle: unknown, current: string): boolean {
  const a = asStr(eventArticle);
  const b = asStr(current);
  if (!a || !b) return false;
  if (a === b) return true;
  const base = (s: string): string => s.split('/').pop() ?? s;
  return base(a) === base(b);
}

// ── 请求面 ────────────────────────────────────────────────────────────

export const loadVideoStatus = async (
  article: string, opts: RequestOptions = {},
): Promise<VideoStatusView> =>
  parseVideoStatus(await getJSON<Record<string, unknown>>(
    `/api/video/status?article=${encodeURIComponent(asStr(article))}`,
    { abortKey: 'design:video-status', ...opts },
  ));

/** POST /api/action/video_render → job_id（长动作；调用方接 `waitForJob`）。 */
export async function submitVideoRender(
  article: string, params: VideoRenderParams = {}, opts: RequestOptions = {},
): Promise<string> {
  const res = await postJSON<Record<string, unknown>>(
    '/api/action/video_render', buildRenderRequest(article, params), opts,
  );
  const jobId = asStr(res.job_id);
  if (!jobId) throw new Error('服务端未返回 job_id');
  return jobId;
}

export const attachVideoToArticle = (
  article: string, opts: RequestOptions = {},
): Promise<Record<string, unknown>> =>
  postJSON<Record<string, unknown>>('/api/video/attach', buildAttachRequest(article), opts);
