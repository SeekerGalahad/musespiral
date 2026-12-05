/**
 * Tier C F3：衍生页签纯函数（Doc 04 §6.2「frontend/tests/book_*.test.ts」；
 * vitest 为 node 环境、无 jsdom——只测纯函数，DOM 行为由 §八走查覆盖）。
 *
 * 口径对齐后端（03 §一/§二/§四 + C5 已落地面）：
 * - shotSizeLabel / keyframeStatusLabel ↔ drama_board 景别枚举 / media.status
 * - usedCalls / nextCalls / callsCounterText ↔ keyframe_service「先计数后调用」
 *   （03 §2.2：重抽每次 +1 计数、无自动重试）
 * - animaticReady ↔ 03 §2.4「至少一镜已确认」
 * - planHeadline / missingAssetLines ↔ build_keyframe_plan {shots, calls, refs, missing_assets}
 * - animaticHeadline ↔ build_animatic_plan（shots / est_seconds / unconfirmed / missing_frames）
 * - shotEditModel / applyShotEdits ↔ 04 §4.6 C「可手工改并保存」
 * - pitchOk / rateOk ↔ core/tts/voice.py normalize_pitch（±50Hz）/ normalize_rate（±100%）
 * - isPendingAttribution / pendingLineCount ↔ 03 §4.2 第④层（unknown 与低置信标黄）
 * - VOICE_OPTIONS ↔ VOICES 14（03 §八 #3）
 */
import { describe, expect, it } from 'vitest';
import {
  MAX_CALLS_DEFAULT,
  MAX_CALLS_HARD,
  SHOT_SIZE_LABELS,
  animaticHeadline,
  animaticReady,
  applyShotEdits,
  approvedCount,
  callsCounterText,
  keyframeStatusLabel,
  keyframeStatusTone,
  missingAssetLines,
  nextCalls,
  planHeadline,
  shotEditModel,
  shotFrameSrc,
  shotRefLabel,
  shotSizeLabel,
  usedCalls,
  type BoardView,
  type ShotView,
} from '../src/views/book_storyboard';
import {
  DEFAULT_VOICE,
  NARRATOR,
  PITCH_MAX_HZ,
  VOICE_OPTIONS,
  castRowsToPayload,
  isPendingAttribution,
  lineProgressText,
  pendingLineCount,
  pitchOk,
  progressText,
  rateOk,
  sourceLabel,
  speakerChoices,
  voiceLabel,
  type ScriptRowView,
} from '../src/views/book_audiobook';

const shot = (over: Partial<ShotView>): ShotView => ({ id: 'SHOT-n000001-001', ...over });

const row = (over: Partial<ScriptRowView>): ScriptRowView => ({
  node: 'n000001',
  line_id: 'L1',
  kind: 'dialogue',
  text: '你来了。',
  speaker: '',
  speaker_source: 'unknown',
  confidence: 'low',
  ...over,
});

describe('book_storyboard 纯函数', () => {
  it('景别标签：枚举转中文，未知值原样回显，空值有兜底', () => {
    expect(shotSizeLabel('CU')).toBe('近景');
    expect(shotSizeLabel('ECU')).toBe('特写');
    expect(Object.keys(SHOT_SIZE_LABELS)).toEqual(['EWS', 'WS', 'FS', 'MS', 'MCU', 'CU', 'ECU']);
    expect(shotSizeLabel('X')).toBe('X');
    expect(shotSizeLabel()).toBe('未标景别');
  });

  it('关键帧状态：五态标签与语气（重抽是动作不是状态）', () => {
    expect(keyframeStatusLabel('pending_review')).toBe('待审');
    expect(keyframeStatusTone('pending_review')).toBe('warn');
    expect(keyframeStatusLabel('approved')).toBe('已确认');
    expect(keyframeStatusTone('approved')).toBe('ok');
    expect(keyframeStatusLabel('failed')).toBe('生成失败');
    expect(keyframeStatusTone('failed')).toBe('err');
    expect(keyframeStatusLabel()).toBe('未生成');
  });

  it('参考图标签：kind 转中文并附实体', () => {
    expect(shotRefLabel(shot({ ref: { kind: 'face', entity: 'c1' } }))).toBe('面部板 · c1');
    expect(shotRefLabel(shot({ ref: { kind: 'master_plate' } }))).toBe('场景母图');
    expect(shotRefLabel(shot({}))).toBe('未定参考图');
  });

  it('已用调用 = 逐镜 calls 求和；计数文案走硬档 12', () => {
    const board: BoardView = {
      shots: [
        shot({ media: { calls: 3 } }),
        shot({ id: 'S2', media: { calls: 2 } }),
        shot({ id: 'S3', media: {} }),
      ],
    };
    expect(usedCalls(board)).toBe(5);
    expect(usedCalls(null)).toBe(0);
    expect(callsCounterText(5, MAX_CALLS_DEFAULT)).toBe('已用 5 / 12 次调用');
    expect(MAX_CALLS_DEFAULT).toBe(12);
    expect(MAX_CALLS_HARD).toBe(40);
  });

  it('重抽计数 +1 的呈现：nextCalls = 现有 + 1，无自动重试路径', () => {
    expect(nextCalls({ calls: 1 })).toBe(2);
    expect(nextCalls({})).toBe(1);
    expect(nextCalls(null)).toBe(1);
  });

  it('动态分镜前置 = 至少一镜确认', () => {
    expect(approvedCount({ shots: [shot({ media: { status: 'approved' } })] })).toBe(1);
    expect(animaticReady({ shots: [shot({ media: { status: 'approved' } })] })).toBe(true);
    expect(animaticReady({ shots: [shot({ media: { status: 'pending_review' } })] })).toBe(false);
    expect(animaticReady(null)).toBe(false);
  });

  it('关键帧计划：标题与缺资产行（缺参考图的镜「先不出」）', () => {
    const plan = {
      shots: 3,
      calls: 2,
      missing_assets: [
        { shot_id: 'S3', ref_kind: 'location_view', reason: 'MISSING_ASSET' },
        { shot_id: 'S4', ref_kind: 'face', reason: 'MISSING_ASSET' },
      ],
    };
    expect(planHeadline(plan)).toBe('3 镜待生成 · 将发起 2 次调用');
    expect(missingAssetLines(plan)).toEqual(['S3：缺 场景视角图（先不出）', 'S4：缺 面部板（先不出）']);
    expect(missingAssetLines({ shots: 1, calls: 1 })).toEqual([]);
  });

  it('动态分镜计划文案：已确认镜数 / 时长 / 未确认 / 缺帧', () => {
    const plan = {
      shots: [{ shot_id: 'S1' }, { shot_id: 'S2' }],
      calls: 0,
      est_seconds: 5.25,
      unconfirmed: [{ shot_id: 'S3', status: 'empty' }],
      missing_frames: [{ shot_id: 'S4' }],
    };
    expect(animaticHeadline(plan)).toBe('2 镜已确认 · 约 5.3 秒 · 1 镜未确认（先不入） · 1 镜缺帧');
  });

  it('分镜表编辑模型：镜号外的四列（景别 / 人物 / 画面 / 台词）', () => {
    const model = shotEditModel(
      shot({
        shot_size: 'MS',
        cast: [{ id: 'c1' }, { id: 'c2' }],
        action: '他把刀放在桌上。',
        dialogue: [{ text: '你来了。', speaker: 'c1' }, { text: '嗯。' }],
      }),
    );
    expect(model).toEqual({ size: 'MS', cast: 'c1、c2', action: '他把刀放在桌上。', dialogue: '你来了。\n嗯。' });
  });

  it('applyShotEdits：只改被编辑的镜，落回人物/台词结构，其余字段与镜序不变', () => {
    const board: BoardView = {
      project: { aspect_ratio: '9:16' },
      shots: [
        shot({ shot_size: 'MS', cast: [{ id: 'c1', expression: 'calm' }], action: 'old', dialogue: [{ text: 'a', speaker: 'c1', mode: 'on' }] }),
        shot({ id: 'S2', shot_size: 'CU', action: 'keep', media: { calls: 1 } }),
      ],
    };
    const out = applyShotEdits(board, {
      'SHOT-n000001-001': { size: 'CU', cast: 'c1、c3', action: 'new', dialogue: '一句\n两句' },
    });
    expect(out.shots?.[0].shot_size).toBe('CU');
    expect(out.shots?.[0].action).toBe('new');
    expect(out.shots?.[0].cast).toEqual([{ id: 'c1', expression: 'calm' }, { id: 'c3' }]);
    expect(out.shots?.[0].dialogue).toEqual([
      { speaker: 'c1', text: '一句', mode: 'on' },
      { speaker: '', text: '两句', mode: 'on' },
    ]);
    expect(out.shots?.[1]).toEqual(board.shots?.[1]);
    expect(out.project).toEqual(board.project);
  });

  it('关键帧字节流 URL：kind 与 v=calls 破缓存（同 id 不复用）', () => {
    const s = shot({ media: { calls: 2 } });
    expect(shotFrameSrc('demo', 'n000001', s, 'preview')).toBe(
      '/api/book/derive/file?slug=demo&node=n000001&shot=SHOT-n000001-001&kind=preview&v=2',
    );
    expect(shotFrameSrc('demo', 'n000001', shot({}), 'asset')).toBe(
      '/api/book/derive/file?slug=demo&node=n000001&shot=SHOT-n000001-001&kind=asset',
    );
  });
});

describe('book_audiobook 纯函数', () => {
  it('音色白名单 = 14 且首个为缺省男声自然档', () => {
    expect(VOICE_OPTIONS.length).toBe(14);
    expect(DEFAULT_VOICE).toBe('zh-CN-YunxiNeural');
    expect(new Set(VOICE_OPTIONS.map((v) => v.value)).size).toBe(14);
  });

  it('音高校验：±50Hz 内通过，缺符号与超限被拒', () => {
    expect(PITCH_MAX_HZ).toBe(50);
    expect(pitchOk('+15Hz')).toBe(true);
    expect(pitchOk('-50Hz')).toBe(true);
    expect(pitchOk('15Hz')).toBe(false); // 缺符号
    expect(pitchOk('+80Hz')).toBe(false); // 超本仓上限
  });

  it('语速校验：±0..100% 通过，缺符号可省，超限被拒', () => {
    expect(rateOk('+10%')).toBe(true);
    expect(rateOk('-100%')).toBe(true);
    expect(rateOk('10%')).toBe(true);
    expect(rateOk('+101%')).toBe(false);
  });

  it('待指认行：unknown 或低置信（界面标黄）', () => {
    expect(isPendingAttribution(row({ speaker_source: 'unknown', confidence: 'low' }))).toBe(true);
    expect(isPendingAttribution(row({ speaker_source: 'explicit', confidence: 'high' }))).toBe(false);
    expect(isPendingAttribution(row({ speaker_source: 'llm', confidence: 'low' }))).toBe(true);
    expect(
      pendingLineCount([
        row({}),
        row({ speaker_source: 'explicit', confidence: 'high' }),
        row({ speaker_source: 'llm', confidence: 'high' }),
      ]),
    ).toBe(1);
  });

  it('来源标签与音色标签：已知映射，未知原样回显', () => {
    expect(sourceLabel('explicit')).toBe('显式');
    expect(sourceLabel('human')).toBe('人工');
    expect(sourceLabel('zzz')).toBe('zzz');
    expect(voiceLabel('zh-CN-XiaoxiaoNeural')).toBe('晓晓 · 女声温柔');
    expect(voiceLabel('panic')).toBe('panic');
    expect(voiceLabel('')).toBe('未设');
  });

  it('说话人选项 = 脚本已解析者 ∪ 音色表角色 ∪ 旁白（不含 narrator 作为角色）', () => {
    const script = [row({ speaker: 'c2' }), row({ speaker: '' })];
    const cast = [{ id: NARRATOR, voice: '', rate: '', pitch: '' }, { id: 'c1', voice: '', rate: '', pitch: '' }, { id: 'c2', voice: '', rate: '', pitch: '' }];
    expect(speakerChoices(script, cast)).toEqual(['c1', 'c2']);
  });

  it('进度文案：章级与行级', () => {
    expect(progressText({ chapters_done: 7, total: 21 })).toBe('已合成 7 / 21 章');
    expect(lineProgressText(7, 21)).toBe('已合成 7 / 21 行');
    expect(progressText(undefined)).toBe('已合成 0 / 0 章');
  });

  it('cast 行 → 保存映射：缺省音色/语速/音高补齐，跳过空 id', () => {
    const payload = castRowsToPayload([
      { id: NARRATOR, voice: '', rate: '', pitch: '' },
      { id: 'c1', voice: 'zh-CN-XiaoyiNeural', rate: '+10%', pitch: '-15Hz' },
      { id: '', voice: 'x', rate: '', pitch: '' },
    ]);
    expect(payload[NARRATOR]).toEqual({ voice: DEFAULT_VOICE, rate: '+0%', pitch: '+0Hz' });
    expect(payload.c1).toEqual({ voice: 'zh-CN-XiaoyiNeural', rate: '+10%', pitch: '-15Hz' });
    expect(payload['']).toBeUndefined();
  });
});
