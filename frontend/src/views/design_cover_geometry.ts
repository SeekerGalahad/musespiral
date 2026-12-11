/**
 * B3-S2 多比例封面裁切的「画幅/裁切/源图/组件装载」层
 * （正典=WaveB3 §3.5.3-1 / §四 B3-S2 Done Criteria）。
 *
 * 为什么独立成块：`design_cover_cropper.ts` 背面板 DOM 与提交编排（守单文件 ≤400 行，
 * 总览 §四.2）。本块只放纯函数 + 只读请求面 + 既有组件的装载器，零 DOM 结构。
 *
 * **不重写裁切引擎**：拖拽/四角缩放/键盘微调/坐标钳位全部复用既有懒加载组件
 * `musespiral/studio/assets/cover-cropper.js`（`window.CoverCropper.mountInline`，A2.2）。
 */
import { getJSON, type RequestOptions } from '../core/api';

export interface CropRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** 目标画幅（`platform` 必须是 `cover_service.platform_choices()` 成员）。 */
export interface RatioPreset {
  readonly id: string;
  readonly label: string;
  readonly platform: string;
  readonly w: number;
  readonly h: number;
}

/**
 * 五档画幅 ↔ 服务端平台码（PLIMITS 唯一事实源实测 2026-12-08）：
 *  - `mp`       900×383（2.35:1）——**唯一写回** `frontmatter.cover` 的平台；
 *  - `xhs`      1242×1656（3:4）；
 *  - `channels` 1080×1080（1:1）——设计稿 §3.5.3 记为 16:9，与 PLIMITS 实际规格不符，
 *               此处按服务端真实值取 1:1（封面尺寸由服务端派生，前端不得自造）；
 *  - `bilibili` 1600×1000（16:10）；
 *  - `juejin`   1600×900（16:9）——16:9 画幅由该平台承担。
 * 非 mp 平台服务端只落 `cover.<platform>.png`，**不写回** frontmatter（既有契约）。
 */
export const RATIO_PRESETS: readonly RatioPreset[] = Object.freeze([
  { id: 'mp', label: '2.35:1 · 公众号 900×383', platform: 'mp', w: 900, h: 383 },
  { id: 'xhs', label: '3:4 · 小红书 1242×1656', platform: 'xhs', w: 1242, h: 1656 },
  { id: 'square', label: '1:1 · 方图 1080×1080', platform: 'channels', w: 1080, h: 1080 },
  { id: 'bilibili', label: '16:10 · B站专栏 1600×1000', platform: 'bilibili', w: 1600, h: 1000 },
  { id: 'wide', label: '16:9 · 横图 1600×900', platform: 'juejin', w: 1600, h: 900 },
]);

export const presetOf = (id: string): RatioPreset =>
  RATIO_PRESETS.find((p) => p.id === id) ?? RATIO_PRESETS[0];

export const ratioOf = (p: RatioPreset): number => p.w / p.h;

/** 归一化裁切框的提交面校验（与 `assistant._action_cover` 的 400 门槛同口径）。 */
export function isValidCrop(crop: CropRect | null | undefined): crop is CropRect {
  if (!crop) return false;
  const vals = [crop.x, crop.y, crop.w, crop.h];
  if (!vals.every((v) => typeof v === 'number' && Number.isFinite(v))) return false;
  if (!(crop.x >= 0 && crop.x < 1) || !(crop.y >= 0 && crop.y < 1)) return false;
  if (!(crop.w >= 0.05 && crop.w <= 1) || !(crop.h >= 0.05 && crop.h <= 1)) return false;
  return crop.x + crop.w <= 1.0005 && crop.y + crop.h <= 1.0005;
}

/** 归一化 → 源图像素矩形（显示用；服务端自行换算，勿回传）。 */
export function cropToPixels(
  crop: CropRect,
  srcW: number,
  srcH: number,
): { left: number; top: number; width: number; height: number } {
  const w = Math.max(1, Math.round(srcW || 0));
  const h = Math.max(1, Math.round(srcH || 0));
  return {
    left: Math.round(crop.x * w),
    top: Math.round(crop.y * h),
    width: Math.round(crop.w * w),
    height: Math.round(crop.h * h),
  };
}

/**
 * 裁切框 → 近似 `background` 预览样式（纯 CSS，零 Canvas）：
 * `background-size` 放大到 `1/w × 1/h`，再用 `background-position` 平移到框内。
 */
export function cropPreviewStyle(crop: CropRect): Record<string, string> {
  const pct = (v: number): string => `${Math.round(v * 10000) / 100}%`;
  const pos = (start: number, size: number): string => {
    const slack = 1 - size;
    // slack=0（满幅）时无位移，避免 0/0
    return pct(slack > 1e-6 ? start / slack : 0);
  };
  return {
    'background-size': `${pct(1 / Math.max(crop.w, 1e-6))} ${pct(1 / Math.max(crop.h, 1e-6))}`,
    'background-position': `${pos(crop.x, crop.w)} ${pos(crop.y, crop.h)}`,
  };
}

/** `POST /api/action/cover` 载荷（`path` 是文章、`image` 是工作区相对源图）。 */
export function buildCoverRequest(params: {
  article: string;
  preset: RatioPreset;
  imageRel: string;
  crop: CropRect;
}): Record<string, unknown> {
  if (!isValidCrop(params.crop)) throw new Error('裁切框越界（x/y ∈ [0,1)，w/h ∈ [0.05,1]）');
  return {
    confirm: true,
    path: params.article,
    route: 'from-image',
    image: params.imageRel,
    platform: params.preset.platform,
    crop: {
      x: params.crop.x,
      y: params.crop.y,
      w: params.crop.w,
      h: params.crop.h,
    },
    write_back: params.preset.platform === 'mp',
  };
}

/** 正文已用图：解析 `GET /api/article/html` 里 `/asset?path=` 重写结果的工作区相对路径。 */
export async function listArticleImages(
  article: string,
  opts: RequestOptions = {},
): Promise<string[]> {
  const rel = String(article ?? '').trim();
  if (!rel) return [];
  const fetchFn = opts.fetchImpl ?? globalThis.fetch.bind(globalThis);
  const text = await fetchFn(`/api/article/html?path=${encodeURIComponent(rel)}`, {
    method: 'GET',
    headers: opts.headers,
    signal: opts.signal,
  })
    .then((res) => (res.ok ? res.text() : ''))
    .catch(() => '');
  const out: string[] = [];
  const re = /\/asset\?path=([^"'&\s>]+)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    let decoded = '';
    try {
      decoded = decodeURIComponent(m[1]);
    } catch {
      continue;
    }
    if (decoded && !out.includes(decoded)) out.push(decoded);
  }
  return out;
}

export interface MaterialImage {
  id: string;
  title: string;
}

/** 素材库图片（`GET /api/materials?type=image`；缩略图走 `/api/materials/file`）。 */
export async function listMaterialImages(opts: RequestOptions = {}): Promise<MaterialImage[]> {
  const res = await getJSON<{ items?: Array<{ id?: string; title?: string; type?: string }> }>(
    '/api/materials?type=image&limit=60',
    opts,
  ).catch(() => null);
  return (res?.items ?? [])
    .filter((m) => m && m.id && (m.type ?? 'image') === 'image')
    .map((m) => ({ id: String(m.id), title: String(m.title || m.id) }));
}

// ── 复用既有裁切组件（零重写）────────────────────────────────────────────

export interface CoverCropperCore {
  getCrop: () => CropRect | null;
  reset: () => void;
  setPlatform: (platform: string) => void;
  setImage: (url: string, initialCrop?: CropRect | null) => void;
  focus: () => void;
  destroy: () => void;
}

export interface CoverCropperApi {
  mountInline: (
    container: HTMLElement,
    opts: {
      imageUrl?: string;
      platform?: string;
      initialCrop?: CropRect | null;
      onChange?: (crop: CropRect | null) => void;
    },
  ) => CoverCropperCore;
}

declare global {
  interface Window {
    CoverCropper?: CoverCropperApi;
  }
}

let cropperAssets: Promise<CoverCropperApi> | null = null;

/** 装载 `assets/cover-cropper.{css,js}`（与 classic `matLoadCropper` 同产物同顺序）。 */
export function loadCoverCropper(): Promise<CoverCropperApi> {
  if (typeof window !== 'undefined' && window.CoverCropper?.mountInline) {
    return Promise.resolve(window.CoverCropper);
  }
  if (cropperAssets) return cropperAssets;
  cropperAssets = new Promise<CoverCropperApi>((resolve, reject) => {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = 'assets/cover-cropper.css';
    link.onload = () => {
      const script = document.createElement('script');
      script.src = 'assets/cover-cropper.js';
      script.onload = () => {
        const api = window.CoverCropper;
        if (api?.mountInline) resolve(api);
        else reject(new Error('cover-cropper.js 未导出 CoverCropper.mountInline'));
      };
      script.onerror = () => reject(new Error('裁切组件脚本加载失败'));
      document.head.appendChild(script);
    };
    link.onerror = () => reject(new Error('裁切组件样式加载失败'));
    document.head.appendChild(link);
  }).catch((err: unknown) => {
    cropperAssets = null;
    throw err;
  });
  return cropperAssets;
}

/** 壳层确认弹层（`askConfirm`）；TS 独立环境回落放行（同 deconstruct_panel 纪律）。 */
export function confirmGate(
  title: string,
  message: string,
  okText: string,
): Promise<boolean> {
  const w = window as unknown as {
    askConfirm?: (o: { title?: string; message?: string; confirmText?: string }) => Promise<boolean>;
  };
  if (typeof w.askConfirm === 'function') return w.askConfirm({ title, message, confirmText: okText });
  return Promise.resolve(true);
}
