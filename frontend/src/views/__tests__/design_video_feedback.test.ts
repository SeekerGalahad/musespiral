/**
 * B3-S4 讲解视频试片工作台 + `#insight` 反馈聚类入篮
 * （WaveB3 §3.5.3-4 / §3.5.3-5 / §四 B3-S4 Done Criteria）。
 *
 * vitest node 环境、无 jsdom——只测纯函数与「假 fetch」的请求形状（同
 * design_workbench.test.ts / design_grids.test.ts 的纪律）；DOM 挂载行为由 §八 走查清单覆盖。
 *
 * 口径对齐后端（实测 2026-12-08）：
 * - `parseVideoStatus` ↔ `video_actions._video_status_payload`（`mp4_path`/`mp4_exists`/
 *   `storyboard`；**无** `duration_sec`，时长在 `storyboard.total_duration_s`）；
 * - `buildRenderRequest` ↔ `_action_video_render`（ratio 必须 ∈ VIDEO_RATIOS，voice 白名单）
 *   且**不含 attach/write_back/media**（合成绝不改正文）；
 * - `buildAttachRequest` ↔ `video_service.attach_video`（`{confirm, article, add_chapters}`）；
 * - `videoExportPath` ↔ `GET /api/video/export?article=&include_mp4=0|1`；
 * - `buildInsightTrayInput` ↔ 设计 §3.5.3-5 原文条目形状（`id='fb:'+content_hash`）；
 * - `persistedIdFor` ↔ `feedback_service._persist_insights` 的 `material_ids` 同序同长。
 */
import { describe, expect, it, vi } from 'vitest';

import {
  DEFAULT_INCLUDE_MP4,
  DEFAULT_VIDEO_RATIO,
  DEFAULT_VIDEO_THEME,
  VIDEO_THEMES,
  attachVideoToArticle,
  buildAttachRequest,
  buildRenderRequest,
  chapterJumpTarget,
  formatClock,
  loadVideoStatus,
  normalizeVideoRatio,
  normalizeVideoTheme,
  normalizeVideoVoice,
  parseVideoStatus,
  sameArticle,
  submitVideoRender,
  videoExportPath,
  videoJobSummary,
  videoStatusSummary,
} from '../design_video_model';
import { VIDEO_RATIO_OPTIONS } from '../design_video_model';
import {
  FEEDBACK_FILE_ACCEPT,
  MAX_FEEDBACK_FILE_BYTES,
  buildInsightTrayInput,
  checkFeedbackFile,
  composeInsightHash,
  enhanceInsightRadar,
  feedbackKindLabel,
  formatFromFileName,
  importAudienceFeedback,
  insightCardHtml,
  persistedIdFor,
  persistedIdsOf,
} from '../feedback_panel';
import {
  buildRadarTrayInput,
  decorateRadarRows,
  stopInsightRadarObserver,
} from '../insight_radar_tray';

type FetchFn = typeof fetch;
type Calls = Array<[RequestInfo | URL, RequestInit | undefined]>;

function mockFetchSeq(bodies: Array<Record<string, unknown>>, status = 200): FetchFn {
  let i = 0;
  return vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
    const body = bodies[Math.min(i, bodies.length - 1)] ?? { ok: true };
    i += 1;
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as unknown as FetchFn;
}

const callsOf = (f: FetchFn): Calls => (f as unknown as { mock: { calls: Calls } }).mock.calls;
const sentBody = (f: FetchFn, i = 0): Record<string, unknown> =>
  JSON.parse(String(callsOf(f)[i]?.[1]?.body ?? '{}')) as Record<string, unknown>;

const statusPayload = {
  ok: true, exists: true, mp4_exists: true, mp4_path: '2026-12/demo.video/demo.mp4',
  article: '2026-12/demo.md', srt_exists: true, script_exists: true, unmapped_exists: true, attached: false,
  storyboard: {
    total_duration_s: 92.5, renderer: 'pillow', ratio: '9:16', theme: 'mint',
    chapters: [{ t: 0, ts: '00:00', label: '开篇', slide_id: 's01' },
      { t: 47.6, ts: '00:47', label: ' 中段  要点 ', slide_id: 's04' }, 'dirty-row'],
    slides: [{ slide_id: 's01', index: 1, kind: 'cover', title: '开篇', start_s: 0, duration_s: 6.2, speech_text: '大家好', overflow_warn: false },
      { slide_id: 's02', index: 2, kind: 'code', title: '代码', start_s: 6.6, duration_s: 9, speech_text: '', overflow_warn: true },
      { slide_id: '', title: '缺 id' }],
    unmapped: [{ block_index: 3, type: 'table', section: '对比', summary: '表格(3列×4行)', reason: '表格需手动补镜' }],
  },
};

describe('B3-S4 视频状态读面（parseVideoStatus / videoStatusSummary）', () => {
  it('时长取 storyboard.total_duration_s（读面没有 duration_sec 字段）', () => {
    const v = parseVideoStatus(statusPayload);
    expect(v.durationS).toBe(92.5);
    expect(v.mp4Exists).toBe(true);
    expect(v.mp4Path).toBe('2026-12/demo.video/demo.mp4');
    expect(v.renderer).toBe('pillow');
    expect(v.ratio).toBe('9:16');
    expect(v.theme).toBe('mint');
  });

  it('脏行被丢弃（缺 slide_id / 非对象章节），白名单字段各自兜底', () => {
    const v = parseVideoStatus(statusPayload);
    expect(v.slides.map((s) => s.slideId)).toEqual(['s01', 's02']);
    expect(v.chapters.map((c) => c.label)).toEqual(['开篇', '中段 要点']); // 空白折叠
    expect(v.chapters[1].t).toBe(47.6);
    expect(v.slides[1].speech).toBe('');
    expect(v.slides[1].overflowWarn).toBe(true);
    expect(v.overflowCount).toBe(1);
    expect(v.unmapped).toHaveLength(1);
    expect(v.unmapped[0]).toMatchObject({ type: 'table', summary: '表格(3列×4行)' });
  });

  it('空 storyboard / 非对象入参 → 全空视图（不抛、不画假数据）', () => {
    for (const bad of [null, undefined, {}, { storyboard: null }, { storyboard: [] }]) {
      const v = parseVideoStatus(bad);
      expect(v.slides).toEqual([]);
      expect(v.chapters).toEqual([]);
      expect(v.unmapped).toEqual([]);
      expect(v.exists).toBe(false);
      expect(v.durationS).toBe(0);
    }
  });

  it('状态条三态 + 已绑定变体', () => {
    const base = parseVideoStatus({});
    expect(videoStatusSummary(base)).toContain('尚未生成讲解视频');
    const board = parseVideoStatus({ exists: true, storyboard: { total_duration_s: 12, slides: [{ slide_id: 's01' }] } });
    expect(videoStatusSummary(board)).toContain('已生成分镜');
    expect(videoStatusSummary(board)).toContain('尚未合成 MP4');
    const done = parseVideoStatus(statusPayload);
    expect(videoStatusSummary(done)).toContain('MP4 已生成');
    expect(videoStatusSummary(done)).toContain('尚未绑定');
    const attached = parseVideoStatus({ ...statusPayload, attached: true });
    expect(videoStatusSummary(attached)).toContain('已绑定至 frontmatter.media');
  });

  it('formatClock / chapterJumpTarget 钳位', () => {
    expect(formatClock(0)).toBe('0:00');
    expect(formatClock(12)).toBe('0:12');
    expect(formatClock(92.9)).toBe('1:32');
    expect(formatClock(3725)).toBe('1:02:05');
    expect(formatClock(-5)).toBe('0:00');
    expect(formatClock(Number.NaN)).toBe('0:00');
    expect(chapterJumpTarget({ t: 10 }, 92)).toBe(10);
    expect(chapterJumpTarget({ t: 200 }, 92)).toBe(92);
    expect(chapterJumpTarget({ t: 'x' }, 92)).toBe(0);
    expect(chapterJumpTarget(null, 92)).toBe(0);
    expect(chapterJumpTarget({ t: 10 }, 0)).toBe(10);
  });
});

describe('B3-S4 视频写面（合成绝不动正文 / 绑定需确认 / 导出 URL）', () => {
  it('buildRenderRequest 只带合成五键，无 attach/write_back/media', () => {
    const req = buildRenderRequest('2026-12/demo.md', { ratio: '9:16', theme: 'mint', voice: 'zh-CN-XiaoxiaoNeural' });
    expect(req).toEqual({
      confirm: true,
      article: '2026-12/demo.md',
      ratio: '9:16',
      theme: 'mint',
      voice: 'zh-CN-XiaoxiaoNeural',
    });
    for (const forbidden of ['attach', 'write_back', 'media', 'chapters', 'add_chapters']) {
      expect(Object.keys(req)).not.toContain(forbidden);
    }
  });

  it('buildRenderRequest 归一非法画幅/主题/声线（不自造服务端会 400 的值）', () => {
    expect(normalizeVideoRatio('4:3')).toBe(DEFAULT_VIDEO_RATIO);
    expect(normalizeVideoRatio('9:16')).toBe('9:16');
    expect(normalizeVideoTheme('neon')).toBe(DEFAULT_VIDEO_THEME);
    for (const t of VIDEO_THEMES) expect(normalizeVideoTheme(t)).toBe(t);
    expect(normalizeVideoVoice('xx-XX-Fake')).toBe('zh-CN-YunxiNeural');
    const req = buildRenderRequest('a.md');
    expect(req.ratio).toBe(DEFAULT_VIDEO_RATIO);
    expect(req.theme).toBe(DEFAULT_VIDEO_THEME);
    expect(req.voice).toBe('zh-CN-YunxiNeural');
    expect(VIDEO_RATIO_OPTIONS.map((o) => o.value)).toEqual(['16:9', '9:16']);
  });

  it('buildRenderRequest 空文章直接抛（不发出无目标请求）', () => {
    expect(() => buildRenderRequest('  ')).toThrow('先选择文章');
    expect(() => buildAttachRequest('')).toThrow('先选择文章');
    expect(() => videoExportPath('')).toThrow('先选择文章');
  });

  it('buildAttachRequest 恒 sharpe confirm:true + add_chapters', () => {
    expect(buildAttachRequest('a.md')).toEqual({ confirm: true, article: 'a.md', add_chapters: true });
    expect(buildAttachRequest('a.md', false).add_chapters).toBe(false);
  });

  it('videoExportPath 默认 include_mp4=0，显式 1 才打包 MP4', () => {
    expect(DEFAULT_INCLUDE_MP4).toBe(false);
    expect(videoExportPath('2026-12/demo.md')).toBe(
      '/api/video/export?article=2026-12%2Fdemo.md&include_mp4=0',
    );
    expect(videoExportPath('2026-12/demo.md', true)).toBe(
      '/api/video/export?article=2026-12%2Fdemo.md&include_mp4=1',
    );
  });

  it('videoJobSummary：失败透出原因，完成汇总卡数/时长/未进片', () => {
    expect(videoJobSummary({ status: 'failed', error: 'ffmpeg 缺失' })).toEqual({
      ok: false,
      text: '视频合成失败：ffmpeg 缺失',
    });
    const okRes = videoJobSummary({
      status: 'done',
      result: { slides_count: 6, duration_s: 120, unmapped_count: 2 },
    });
    expect(okRes.ok).toBe(true);
    expect(okRes.text).toContain('6 卡');
    expect(okRes.text).toContain('2:00');
    expect(okRes.text).toContain('2 条未进片');
  });

  it('sameArticle：rel 全等或裸文件名相同都算命中', () => {
    expect(sameArticle('2026-12/demo.md', '2026-12/demo.md')).toBe(true);
    expect(sameArticle('demo.md', '2026-12/demo.md')).toBe(true);
    expect(sameArticle('2026-12/other.md', '2026-12/demo.md')).toBe(false);
    expect(sameArticle('', 'a.md')).toBe(false);
    expect(sameArticle('a.md', '')).toBe(false);
  });

  it('loadVideoStatus GET 读面 URL（abortKey 固定）', async () => {
    const f = mockFetchSeq([statusPayload]);
    const v = await loadVideoStatus('2026-12/demo.md', { fetchImpl: f });
    expect(String(callsOf(f)[0][0])).toBe('/api/video/status?article=2026-12%2Fdemo.md');
    expect(v.mp4Exists).toBe(true);
  });

  it('submitVideoRender POST /api/action/video_render 并回 job_id；缺 job_id 抛', async () => {
    const f = mockFetchSeq([{ ok: true, job_id: 'job-1' }]);
    await expect(submitVideoRender('a.md', { ratio: '16:9' }, { fetchImpl: f })).resolves.toBe('job-1');
    expect(String(callsOf(f)[0][0])).toBe('/api/action/video_render');
    expect(sentBody(f)).toMatchObject({ confirm: true, article: 'a.md', ratio: '16:9' });

    const bad = mockFetchSeq([{ ok: true }]);
    await expect(submitVideoRender('a.md', {}, { fetchImpl: bad })).rejects.toThrow('job_id');
  });

  it('attachVideoToArticle POST /api/video/attach 带 confirm 与 add_chapters', async () => {
    const f = mockFetchSeq([{ ok: true, media: { kind: 'video' } }]);
    await attachVideoToArticle('a.md', { fetchImpl: f });
    expect(String(callsOf(f)[0][0])).toBe('/api/video/attach');
    expect(sentBody(f)).toEqual({ confirm: true, article: 'a.md', add_chapters: true });
  });
});

describe('B3-S4 反馈文件导入（≤ 2 MB 前端预算）', () => {
  it('体积上限 2 MB，超限给中文原因', () => {
    expect(MAX_FEEDBACK_FILE_BYTES).toBe(2 * 1024 * 1024);
    expect(FEEDBACK_FILE_ACCEPT).toBe('.txt,.csv,.json');
    expect(checkFeedbackFile({ name: 'a.txt', size: 1024 })).toEqual({ ok: true });
    expect(checkFeedbackFile({ name: 'a.txt', size: MAX_FEEDBACK_FILE_BYTES }).ok).toBe(true);
    const over = checkFeedbackFile({ name: 'a.txt', size: MAX_FEEDBACK_FILE_BYTES + 1 });
    expect(over.ok).toBe(false);
    expect(over.reason).toContain('2 MB');
  });

  it('类型白名单 + 缺失/脏 size 一律拒', () => {
    expect(checkFeedbackFile({ name: 'a.md', size: 10 }).reason).toContain('.txt / .csv / .json');
    expect(checkFeedbackFile(null).ok).toBe(false);
    expect(checkFeedbackFile({ name: 'a.txt', size: 'big' }).ok).toBe(false);
    expect(checkFeedbackFile({ name: 'a.txt', size: -1 }).ok).toBe(false);
  });

  it('扩展名 → 解析格式', () => {
    expect(formatFromFileName('x.JSON')).toBe('json');
    expect(formatFromFileName('x.csv')).toBe('csv');
    expect(formatFromFileName('x.txt')).toBe('text');
    expect(formatFromFileName('x')).toBe('text');
  });
});

describe('B3-S4 洞察入篮与启动会话（设计 §3.5.3-5 原文形状）', () => {
  const ins = {
    topic: '剪辑太慢怎么提速',
    kind: 'pain_point',
    count: 7,
    score: 80,
    platform: 'bilibili',
    sample_quotes: ['导出要半小时', ' ', '订阅号没提示'],
    high_intent: true,
    content_hash: 'abc123def456',
  };

  it('buildInsightTrayInput：id=fb:<content_hash>、kind=material、ref.materialId+quotes', () => {
    const input = buildInsightTrayInput(ins, 'a1b2c3d4e5f6', 'bilibili');
    expect(input).toEqual({
      id: 'fb:abc123def456',
      kind: 'material',
      title: '剪辑太慢怎么提速',
      subtitle: 'bilibili受众痛点',
      ref: { materialId: 'a1b2c3d4e5f6', quotes: ['导出要半小时', '订阅号没提示'] },
    });
  });

  it('buildInsightTrayInput：无 hash 回退标题作 id；空标题 → null', () => {
    const noHash = buildInsightTrayInput({ topic: 'T', sample_quotes: [] }, '', 'xhs');
    expect(noHash?.id).toBe('fb:T');
    expect(noHash?.subtitle).toBe('xhs受众痛点');
    expect(noHash?.ref).toEqual({ materialId: '', quotes: [] });
    expect(buildInsightTrayInput({ topic: '   ' }, 'mid')).toBeNull();
    expect(buildInsightTrayInput(null)).toBeNull();
  });

  it('composeInsightHash：from=insight + title + mids（无 mid 时不带该键）', () => {
    expect(composeInsightHash(ins, 'a1b2c3d4e5f6')).toBe(
      `#compose?from=insight&title=${encodeURIComponent('剪辑太慢怎么提速')}&mids=a1b2c3d4e5f6`,
    );
    expect(composeInsightHash(ins)).toBe(
      `#compose?from=insight&title=${encodeURIComponent('剪辑太慢怎么提速')}`,
    );
  });

  it('persistedIdsOf / persistedIdFor 与服务端 material_ids 同序对齐（保位不错配）', () => {
    // 服务端 _persist_insights 对**每条**洞察都 append 一个 id（新建或已存在），
    // 故 material_ids.length === insights.length，下标即洞察下标。
    const payload = { ok: true, persisted: { material_ids: ['m1', '', 'm3'] } };
    expect(persistedIdsOf(payload)).toEqual(['m1', '', 'm3']);
    expect(persistedIdFor(payload, 0)).toBe('m1');
    expect(persistedIdFor(payload, 1)).toBe('');   // 空位不被过滤，避免后续 id 前移错配
    expect(persistedIdFor(payload, 2)).toBe('m3');
    expect(persistedIdFor(payload, 9)).toBe('');
    expect(persistedIdsOf({ ok: true })).toEqual([]);
    expect(persistedIdFor(null, 0)).toBe('');
  });

  it('insightCardHtml：kind 徽章 + 高意向 + 计数/分值 + 引用证据 + 双按钮', () => {
    const html = insightCardHtml(ins, 2, 'a1b2c3d4e5f6');
    expect(html).toContain('痛点');
    expect(html).toContain('高意向');
    expect(html).toContain('×7');
    expect(html).toContain('分值 80');
    expect(html).toContain('引用证据 2 条');
    expect(html).toContain('导出要半小时');
    expect(html).toContain('🧺 加入创作篮');
    expect(html).toContain('⚡ 启动创作会话');
    expect(html).toContain('data-fb-tray="2"');
    expect(html).toContain('data-fb-session="2"');
    // 引用做 HTML 转义（评论原文可能含尖括号）
    const xss = insightCardHtml({ topic: '<img onerror=1>', sample_quotes: ['<script>'] }, 0, '');
    expect(xss).not.toContain('<script>');
    expect(xss).toContain('&lt;script&gt;');
  });

  it('insightCardHtml：未落库的洞察给 title 提示，缺引用给如实空态', () => {
    const html = insightCardHtml({ topic: 'T', kind: 'question' }, 0, '');
    expect(html).toContain('该聚类暂无原话引用');
    expect(html).toContain('未写入素材库');
    expect(html).not.toContain('高意向');
  });

  it('feedbackKindLabel 三类 + 未知兜底', () => {
    expect(feedbackKindLabel('pain_point')).toBe('痛点');
    expect(feedbackKindLabel('question')).toBe('疑问');
    expect(feedbackKindLabel('danmaku_peak')).toBe('弹幕高峰');
    expect(feedbackKindLabel('other')).toBe('洞察');
  });

  it('importAudienceFeedback 仍发 confirm:true 到 /api/feedback/import（B1-3 契约不回退）', async () => {
    const f = mockFetchSeq([{ ok: true, insights: [], persisted: { material_ids: [] } }]);
    await importAudienceFeedback({ text: '评论', format: 'text', platform: 'xhs' }, { fetchImpl: f });
    expect(String(callsOf(f)[0][0])).toBe('/api/feedback/import');
    expect(sentBody(f)).toMatchObject({ confirm: true, text: '评论', format: 'text', platform: 'xhs' });
  });
});

describe('B3-S4 选题雷达行「🧺 入篮」（无侵入 + 幂等）', () => {
  it('buildRadarTrayInput：标题裁到 80 字，素材链接顺带带 materialId', () => {
    const input = buildRadarTrayInput('  AI 编程  ', '#material?m=a1b2c3d4e5f6');
    expect(input).toEqual({
      id: 'radar:AI 编程',
      kind: 'material',
      title: 'AI 编程',
      subtitle: '选题雷达 · 候选选题',
      ref: { materialId: 'a1b2c3d4e5f6', source: 'topic_radar' },
    });
    expect(buildRadarTrayInput('T', 'https://example.com/x')?.ref).toEqual({ source: 'topic_radar' });
    expect(buildRadarTrayInput('T')?.ref).toEqual({ source: 'topic_radar' });
    expect(buildRadarTrayInput('x'.repeat(200))?.title).toHaveLength(80);
    expect(buildRadarTrayInput('  ')).toBeNull();
  });

  it('decorateRadarRows / enhanceInsightRadar 在无 DOM 环境安全降级（不抛）', () => {
    // node 环境无 document：入口各自早退（返回 0），绝不抛 ReferenceError
    expect(decorateRadarRows({ querySelectorAll: () => [] } as unknown as ParentNode)).toBe(0);
    expect(decorateRadarRows(null as unknown as ParentNode)).toBe(0);
    expect(enhanceInsightRadar()).toBe(0);
    stopInsightRadarObserver();
  });
});
