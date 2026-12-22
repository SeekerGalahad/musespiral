/**
 * B3-S2 `#design` 多模工作台壳 + 多比例裁切纯函数（WaveB3 §3.5.2/§3.5.3-1 / §四 B3-S2）。
 *
 * vitest node 环境、无 jsdom——只测纯函数与「假宿主」的请求形状（同
 * column_workbench.test.ts 的纪律）；DOM 挂载行为由 §八 走查清单覆盖。
 *
 * 口径对齐后端（实测 2026-12-08）：
 * - `styles` ↔ `deck_style.normalize_style_lock`（theme ≤32 / color_slot 白名单 /
 *   ref_material_id 12 位小写 hex / prompt_prefix ≤300）；
 * - `saveStyleLock` ↔ `POST /api/visual/save`（design 存在）或
 *   `POST /api/xhs_deck/build`（否则；deck 侧 `{}` 才是清除，`null` 是保留旧锁）；
 * - `buildCoverRequest` ↔ `studio/handlers/assist.py::_action_cover` 的 400 门槛；
 * - `RATIO_PRESETS` ↔ `services/publish/cover_service.platform_choices()` + PLIMITS。
 */
import { describe, expect, it, vi } from 'vitest';

import {
  DESIGN_MODES,
  STYLE_LOCK_PREFIX_MAX,
  DEFAULT_STYLE_THEME,
  buildStyleLockPayload,
  loadStyleLock,
  pickStyleLock,
  previewRefOf,
  registeredPanelModes,
  resolveDesignMode,
  saveStyleLock,
  styleLockSummary,
  withStylePrefix,
} from '../design_workbench';
import { deckBuildParams } from '../design_style_lock';
import {
  BRAND_KIT_THEMES,
  buildDeleteBrandKitPayload,
  buildSaveBrandKitPayload,
  buildSetDefaultBrandKitPayload,
  slugifyBrandKitId,
} from '../design_brand_kit';
import { deckOutlineParams } from '../design_deck_grid';
import {
  RATIO_PRESETS,
  buildCoverRequest,
  cropPreviewStyle,
  cropToPixels,
  isValidCrop,
  presetOf,
  ratioOf,
} from '../design_cover_cropper';
import { listArticleImages } from '../design_cover_geometry';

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

describe('B3-S2 + C1 六模式切换（DESIGN_MODES / resolveDesignMode）', () => {
  it('六模式齐全且 single 在首位（默认模式，原编辑器零回归）', () => {
    expect(DESIGN_MODES.map((m) => m.id)).toEqual(['single', 'crop', 'deck', 'video', 'compare', 'dna']);
    expect(DESIGN_MODES[0].id).toBe('single');
  });

  it('未知/空/非字符串一律回落 single', () => {
    expect(resolveDesignMode('crop')).toBe('crop');
    expect(resolveDesignMode('compare')).toBe('compare');
    expect(resolveDesignMode('dna')).toBe('dna');
    expect(resolveDesignMode('nope')).toBe('single');
    expect(resolveDesignMode('')).toBe('single');
    expect(resolveDesignMode(null)).toBe('single');
    expect(resolveDesignMode(42)).toBe('single');
  });

  it('B3-S3/S4/C1：crop / deck / video / compare / dna 面板已注册（各自独立懒加载 chunk）', () => {
    // 壳装载时登记五家工厂：crop（B3-S2）+ deck / compare（B3-S3）+ video（B3-S4）+ dna（C1）。
    // 真挂载走动态 import()，不在本测试域内（node 环境无 DOM）。
    const modes = registeredPanelModes();
    expect(modes).toContain('crop');
    expect(modes).toContain('deck');
    expect(modes).toContain('compare');
    expect(modes).toContain('video'); // B3-S4 讲解视频试片
    expect(modes).toContain('dna'); // C1 风格基因库
    expect(modes).not.toContain('single'); // single 是原编辑器，无面板工厂
  });
});

describe('B3-S2 系列视觉锚点（style_lock 纯函数）', () => {
  it('styleLockSummary 未锁定 / 全字段', () => {
    expect(styleLockSummary(null)).toBe('未锁定');
    expect(styleLockSummary(undefined)).toBe('未锁定');
    // 空对象 = 什么都没锁（服务端未锁定恒给 null；空对象防御为未锁定）
    expect(styleLockSummary({})).toBe('未锁定');
    expect(styleLockSummary({ theme: 'ember' })).toBe('ember');
    expect(
      styleLockSummary({
        theme: 'ember',
        color_slot: 'primary',
        ref_material_id: 'a1b2c3d4e5f6',
        prompt_prefix: '胶片暖调',
      }),
    ).toBe('ember · 色槽 primary · 参考图 a1b2c3d4e5f6 · 前缀 4 字');
  });

  it('withStylePrefix 拼接幂等，空前缀原样返回', () => {
    expect(withStylePrefix(' 加一只猫 ', { prompt_prefix: '胶片暖调' })).toBe('胶片暖调，加一只猫');
    expect(withStylePrefix('胶片暖调，加一只猫', { prompt_prefix: '胶片暖调' })).toBe(
      '胶片暖调，加一只猫',
    );
    expect(withStylePrefix('加一只猫', null)).toBe('加一只猫');
    expect(withStylePrefix('加一只猫', { prompt_prefix: '   ' })).toBe('加一只猫');
    expect(withStylePrefix('', { prompt_prefix: '胶片暖调' })).toBe('胶片暖调');
  });

  it('buildStyleLockPayload 四字段全空 → null（清除），否则归一 + 截断', () => {
    expect(buildStyleLockPayload({ theme: '', color_slot: '', ref_material_id: '', prompt_prefix: '' })).toBeNull();
    expect(buildStyleLockPayload({ theme: '  ', color_slot: ' ', ref_material_id: ' ', prompt_prefix: ' ' })).toBeNull();
    const full = buildStyleLockPayload({
      theme: 'ember',
      color_slot: 'primary',
      ref_material_id: 'a1b2c3d4e5f6',
      prompt_prefix: '  胶片暖调  ',
    });
    expect(full).toEqual({
      theme: 'ember',
      color_slot: 'primary',
      ref_material_id: 'a1b2c3d4e5f6',
      prompt_prefix: '胶片暖调',
    });
    // 只有色槽也视为「已锁定」，theme 补缺省（与 normalize_style_lock 同口径）
    expect(buildStyleLockPayload({ theme: '', color_slot: 'accent', ref_material_id: '', prompt_prefix: '' }))
      .toEqual({ theme: DEFAULT_STYLE_THEME, color_slot: 'accent', ref_material_id: null, prompt_prefix: '' });
    // 前缀超 300 截断（服务端 400 门之前先自截）
    const long = buildStyleLockPayload({
      theme: '',
      color_slot: '',
      ref_material_id: '',
      prompt_prefix: 'x'.repeat(STYLE_LOCK_PREFIX_MAX + 50),
    });
    expect(String(long?.prompt_prefix).length).toBe(STYLE_LOCK_PREFIX_MAX);
  });

  it('pickStyleLock 设计稿优先，两侧皆空 → null', () => {
    expect(pickStyleLock({ theme: 'ember' }, { theme: 'mint' })?.theme).toBe('ember');
    expect(pickStyleLock(null, { theme: 'mint' })?.theme).toBe('mint');
    expect(pickStyleLock(null, undefined)).toBeNull();
    expect(pickStyleLock({}, { theme: 'mint' })?.theme).toBe('mint');
  });

  it('#27 deckBuildParams：有锁透传 theme+style_lock；无锁空参（不误清）', () => {
    expect(deckBuildParams(null)).toEqual({});
    expect(deckBuildParams(undefined)).toEqual({});
    expect(deckBuildParams({ theme: '   ' })).toEqual({});
    const lock = { theme: 'ember', color_slot: 'primary', ref_material_id: null, prompt_prefix: 'x' };
    expect(deckBuildParams(lock)).toEqual({ theme: 'ember', style_lock: lock });
    // deck_deck_grid 侧薄包装与纯函数同口径（导入链不死）
    expect(deckOutlineParams(lock)).toEqual({ theme: 'ember', style_lock: lock });
    expect(deckOutlineParams(null)).toEqual({});
  });

  it('loadStyleLock 双读面合并；404 侧静默为 null', async () => {
    const f = mockFetchSeq([{ ok: true, style_lock: { theme: 'ember', prompt_prefix: 'x' } }]);
    const res = await loadStyleLock('2026-12/demo.md', { fetchImpl: f });
    expect(res.source).toBe('design');
    expect(res.lock?.theme).toBe('ember');
    expect(String(callsOf(f)[0][0])).toBe('/api/visual/design?article=2026-12%2Fdemo.md&optional=1');
    expect(String(callsOf(f)[1][0])).toBe('/api/xhs_deck?article=2026-12%2Fdemo.md');

    const empty = mockFetchSeq([{ ok: true, style_lock: null }]);
    expect((await loadStyleLock('a.md', { fetchImpl: empty })).source).toBe('none');
    expect((await loadStyleLock('', { fetchImpl: empty })).source).toBe('none');
  });

  it('loadStyleLock 设计稿无锁时取 deck 锁', async () => {
    const f = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.includes('/api/visual/design')
        ? { ok: true, style_lock: null }
        : { ok: true, style_lock: { theme: 'mint' } };
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }) as unknown as FetchFn;
    const res = await loadStyleLock('a.md', { fetchImpl: f });
    expect(res.source).toBe('deck');
    expect(res.lock?.theme).toBe('mint');
  });

  it('saveStyleLock 设计稿存在 → POST /api/visual/save（保留 params_overrides 与 preset_id）', async () => {
    const f = mockFetchSeq([
      {
        ok: true,
        kind: 'social',
        template: 'xhs-card',
        params: { title: 'T' },
        params_overrides: { accent: '#123456' },
        preset_id: 'editorial-v1',
        spec: 'xhs-3x4',
        svg: '<svg/>',
        background: null,
        elements: [{ i: 1 }],
        style_lock: null,
      },
      { ok: true, style_lock: { theme: 'ember', prompt_prefix: '胶片暖调' } },
    ]);
    const res = await saveStyleLock('a.md', { theme: 'ember', prompt_prefix: '胶片暖调' }, { fetchImpl: f });
    expect(res.source).toBe('design');
    expect(String(callsOf(f)[1][0])).toBe('/api/visual/save');
    const body = sentBody(f, 1);
    expect(body).toMatchObject({
      confirm: true,
      article: 'a.md',
      kind: 'social',
      template: 'xhs-card',
      params: { title: 'T' },
      params_overrides: { accent: '#123456' },
      preset_id: 'editorial-v1',
      spec: 'xhs-3x4',
      svg: '<svg/>',
      style_lock: { theme: 'ember', prompt_prefix: '胶片暖调' },
    });
  });

  it('saveStyleLock 无设计稿 → POST /api/xhs_deck/build；清除用 {} 而非 null', async () => {
    const f = mockFetchSeq([{ ok: false, error: '无设计稿' }, { ok: true, style_lock: null }]);
    const res = await saveStyleLock('a.md', null, { fetchImpl: f });
    expect(res.source).toBe('deck');
    expect(String(callsOf(f)[1][0])).toBe('/api/xhs_deck/build');
    const body = sentBody(f, 1);
    expect(body.confirm).toBe(true);
    expect(body.article).toBe('a.md');
    expect(body.style_lock).toEqual({});
  });

  it('saveStyleLock 空 article 直接抛（不发请求）', async () => {
    const f = mockFetchSeq([{ ok: true }]);
    await expect(saveStyleLock('  ', null, { fetchImpl: f })).rejects.toThrow('先选择文章');
    expect((f as unknown as { mock: { calls: Calls } }).mock.calls.length).toBe(0);
  });
});

describe('B3-S2 多比例裁切（RATIO_PRESETS / crop 纯函数）', () => {
  it('五档画幅与 PLIMITS 真实规格一致（platform 必须是 platform_choices 成员）', () => {
    expect(RATIO_PRESETS.map((p) => p.id)).toEqual(['mp', 'xhs', 'square', 'bilibili', 'wide']);
    const byPlatform = Object.fromEntries(RATIO_PRESETS.map((p) => [p.platform, p]));
    expect(byPlatform.mp).toMatchObject({ w: 900, h: 383 });
    expect(byPlatform.xhs).toMatchObject({ w: 1242, h: 1656 });
    expect(byPlatform.channels).toMatchObject({ w: 1080, h: 1080 });
    expect(byPlatform.bilibili).toMatchObject({ w: 1600, h: 1000 });
    expect(byPlatform.juejin).toMatchObject({ w: 1600, h: 900 });
    // 2.35:1 / 3:4 / 1:1 / 16:10 / 16:9 的比例口径
    expect(ratioOf(presetOf('mp'))).toBeCloseTo(900 / 383, 6);
    expect(ratioOf(presetOf('xhs'))).toBeCloseTo(3 / 4, 6);
    expect(ratioOf(presetOf('square'))).toBeCloseTo(1, 6);
    expect(ratioOf(presetOf('bilibili'))).toBeCloseTo(1.6, 6);
    expect(ratioOf(presetOf('wide'))).toBeCloseTo(16 / 9, 6);
  });

  it('presetOf 未知 id 回落首档（mp）', () => {
    expect(presetOf('nope').id).toBe('mp');
    expect(presetOf('').id).toBe('mp');
  });

  it('isValidCrop 与 assist._action_cover 的 400 门槛同口径', () => {
    expect(isValidCrop({ x: 0, y: 0, w: 1, h: 1 })).toBe(true);
    expect(isValidCrop({ x: 0.25, y: 0.25, w: 0.5, h: 0.5 })).toBe(true);
    expect(isValidCrop(null)).toBe(false);
    expect(isValidCrop(undefined)).toBe(false);
    // x/y 必须 < 1；w/h ≥ 0.05；x+w / y+h ≤ 1
    expect(isValidCrop({ x: 1, y: 0, w: 0.5, h: 0.5 })).toBe(false);
    expect(isValidCrop({ x: 0, y: -0.1, w: 0.5, h: 0.5 })).toBe(false);
    expect(isValidCrop({ x: 0, y: 0, w: 0.049, h: 0.5 })).toBe(false);
    expect(isValidCrop({ x: 0.6, y: 0, w: 0.5, h: 0.5 })).toBe(false);
    expect(isValidCrop({ x: 0, y: 0, w: Number.NaN, h: 0.5 })).toBe(false);
    expect(isValidCrop({ x: 0, y: 0, w: Infinity, h: 0.5 })).toBe(false);
  });

  it('cropToPixels 归一化 → 源图像素矩形（取整 + 非零兜底）', () => {
    expect(cropToPixels({ x: 0.25, y: 0.1, w: 0.5, h: 0.8 }, 1000, 2000)).toEqual({
      left: 250,
      top: 200,
      width: 500,
      height: 1600,
    });
    expect(cropToPixels({ x: 0, y: 0, w: 1, h: 1 }, 0, 0)).toEqual({
      left: 0,
      top: 0,
      width: 1,
      height: 1,
    });
  });

  it('cropPreviewStyle 产出合法 background-size/position（满幅无位移）', () => {
    const full = cropPreviewStyle({ x: 0, y: 0, w: 1, h: 1 });
    expect(full['background-size']).toBe('100% 100%');
    expect(full['background-position']).toBe('0% 0%');

    const half = cropPreviewStyle({ x: 0.5, y: 0.5, w: 0.5, h: 0.5 });
    expect(half['background-size']).toBe('200% 200%');
    expect(half['background-position']).toBe('100% 100%');

    // 放大倍数与位移必须是百分比串（模板直接拼进 style）
    for (const v of Object.values(cropPreviewStyle({ x: 0.1, y: 0.2, w: 0.3, h: 0.4 }))) {
      expect(v).toMatch(/^-?\d+(\.\d+)?% -?\d+(\.\d+)?%$|^-?\d+(\.\d+)?%$/);
    }
  });

  it('buildCoverRequest 载荷与 from-image 契约一致；mp 才 write_back', () => {
    const crop = { x: 0.1, y: 0.2, w: 0.6, h: 0.5 };
    expect(
      buildCoverRequest({ article: 'a.md', preset: presetOf('mp'), imageRel: 'media/x.png', crop }),
    ).toEqual({
      confirm: true,
      path: 'a.md',
      route: 'from-image',
      image: 'media/x.png',
      platform: 'mp',
      crop,
      write_back: true,
    });
    const xhs = buildCoverRequest({
      article: 'a.md',
      preset: presetOf('xhs'),
      imageRel: 'media/x.png',
      crop,
    });
    expect(xhs.platform).toBe('xhs');
    expect(xhs.write_back).toBe(false);
  });

  it('buildCoverRequest 越界裁切框直接抛（不发出 400 请求）', () => {
    expect(() =>
      buildCoverRequest({
        article: 'a.md',
        preset: presetOf('mp'),
        imageRel: 'media/x.png',
        crop: { x: 0.8, y: 0, w: 0.5, h: 0.5 },
      }),
    ).toThrow('裁切框越界');
  });

  it('listArticleImages 以 text/html 读取 /api/article/html 并去重解析 /asset?path=', async () => {
    const html = '<article><img src="/asset?path=media%2Fa.png"><img src="/asset?path=media%2Fb.jpg"><img src="/asset?path=media%2Fa.png"></article>';
    const f = vi.fn(async () => new Response(html, { status: 200, headers: { 'Content-Type': 'text/html' } })) as unknown as FetchFn;
    expect(await listArticleImages('2026/a.md', { fetchImpl: f })).toEqual(['media/a.png', 'media/b.jpg']);
    expect(String(callsOf(f)[0][0])).toBe('/api/article/html?path=2026%2Fa.md');
    const bad = vi.fn(async () => new Response('not found', { status: 404 })) as unknown as FetchFn;
    expect(await listArticleImages('2026/a.md', { fetchImpl: bad })).toEqual([]);
  });
});

// ── B3-S3 判例 #25：Compare Grid 版本树 ref provider ──────────────────────
describe('previewRefOf：当前会话预览根提取（#25）', () => {
  it('素材 id（12 位小写 hex）优先', () => {
    expect(previewRefOf({ material_id: 'a1b2c3d4e5f6', preview_id: '0123456789abcdef' })).toBe('a1b2c3d4e5f6');
  });

  it('无素材 id 时回落到预览 id（16 位小写 hex）', () => {
    expect(previewRefOf({ preview_id: '0123456789abcdef' })).toBe('0123456789abcdef');
  });

  it('形状非法 / 空对象 / null 一律空串（不编造数据面）', () => {
    expect(previewRefOf({ preview_id: 'XYZ' })).toBe('');
    expect(previewRefOf({ material_id: 'A1B2C3D4E5F6' })).toBe('');
    expect(previewRefOf({})).toBe('');
    expect(previewRefOf(null)).toBe('');
    expect(previewRefOf('nope')).toBe('');
  });
});

describe('DEF-02 Brand Kit CRUD 载荷构造（design_brand_kit）', () => {
  it('主题枚举完整且 save/set_default/delete 载荷均携带 confirm:true', () => {
    expect(BRAND_KIT_THEMES.map((t) => t.id)).toEqual(['lapis', 'vermilion', 'jade', 'amber', 'slate', 'ink']);
    expect(slugifyBrandKitId(' My-Kit ', 'Ignored')).toBe('my-kit');
    expect(slugifyBrandKitId('', 'Deep Sea 01')).toBe('deep-sea-01');
    expect(buildSaveBrandKitPayload({
      id: 'deep-sea',
      name: '深海暖橙',
      theme: 'vermilion',
      bg: '#1B263B',
      surface: '#24344D',
      ink: '#F4F1DE',
      accent: '#E07A5F',
      watermark: 'WM',
      isDefault: true,
    })).toEqual({
      confirm: true,
      action: 'save',
      kit: {
        id: 'deep-sea',
        name: '深海暖橙',
        theme: 'vermilion',
        palette: { bg: '#1B263B', surface: '#24344D', ink: '#F4F1DE', accent: '#E07A5F' },
        watermark: 'WM',
        is_default: true,
      },
    });
    expect(buildSetDefaultBrandKitPayload('Deep-Sea')).toEqual({ confirm: true, action: 'set_default', id: 'deep-sea' });
    expect(buildDeleteBrandKitPayload('Deep-Sea')).toEqual({ confirm: true, action: 'delete', id: 'deep-sea' });
  });
});
