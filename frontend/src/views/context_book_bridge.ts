/**
 * `#book` 创作篮取材桥（Wave B 缺口 #35，懒加载；从 `context_banners.ts` 拆出以守
 * 单文件 ≤ 400 行）。
 *
 * 现役 `#book` 上下文横幅（`from=tray`）只显示创作篮计数 + 「打开创作篮」，无取材
 * 动作；而 `#compose` / `#design` / `#insight` 均能从 `stagingTray` 取材。本模块给
 * `#book` 补齐取材动作，**零新增路由**——只用现役书稿写入/新建节点路径：
 *   `POST /api/book/create` → `POST /api/book/node/create`（首章）→
 *   `GET /api/book/node`（读 sha256 乐观锁）→ `POST /api/book/node/save`（灌入取材正文）。
 *
 * 口径：不编造数据面（读 sha256 走既有 GET 面）；正文种子为「取材参考」清单，正文
 * 零改动既有语义（标题/章节数按现役 create 逻辑）。
 */
import { getJSON, postJSON } from '../core/api';
import { stagingTray, type TrayItem, type TrayItemKind } from '../core/staging_tray';

/** 创作篮条目 → 取材参考的中文标签。 */
export function trayKindLabel(kind: TrayItemKind | string): string {
  switch (kind) {
    case 'material':
      return '素材';
    case 'article':
      return '文章';
    case 'chapter':
      return '章节';
    case 'book':
      return '书稿';
    case 'prompt':
      return '提示词';
    default:
      return '参考';
  }
}

/** 取材参考正文（scene 围栏 + 清单；空篮不产行）。 */
export function buildTraySeedBody(items: TrayItem[], limit = 30): string {
  const lines = items
    .slice(0, limit)
    .map((it) => `> ${trayKindLabel(it.kind)}：${it.title}`);
  return `<!-- ms:scene s01 -->\n<!-- /ms:scene -->\n\n## 取材参考\n\n${lines.join('\n')}\n`;
}

export interface BookFromContextOptions {
  post?: typeof postJSON;
  get?: typeof getJSON;
  trayItems?: TrayItem[];
  slug?: string;
  /** 注入固定书名（缺省取 ctx.title / ctx.book / 首条标题 / 兜底串）。 */
  title?: string;
}

export interface BookFromContextResult {
  slug: string;
  title: string;
  chapterId: string;
  sourceCount: number;
}

/** `from=tray` 到达 `#book` 时：以创作篮取材**新建书稿**并入灌首章参考（零新增路由）。 */
export async function createBookFromContext(
  ctx: { title?: string; book?: string; name?: string },
  opts: BookFromContextOptions = {},
): Promise<BookFromContextResult> {
  const post = opts.post ?? postJSON;
  const get = opts.get ?? getJSON;
  const items = opts.trayItems ?? stagingTray.list();
  const usable = items.filter((it) => it.kind !== 'prompt');
  const title =
    opts.title || ctx.title || ctx.book || ctx.name || usable[0]?.title || '创作篮取材';
  const slug = opts.slug ?? makeSlug(title);

  await post('/api/book/create', { confirm: true, slug, title });
  const created = await post<{ node_id?: string; node?: { id?: string } }>(
    '/api/book/node/create',
    { confirm: true, slug, parent_id: '', kind: 'chapter', title: '第 1 章 · 创作篮取材' },
  );
  const chapterId = String(created.node_id || (created.node && created.node.id) || '');
  if (!chapterId) throw new Error('新建章未返回 node_id');

  const body = buildTraySeedBody(usable);
  const nv = await get<{ sha256?: string }>(
    `/api/book/node?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(chapterId)}`,
  );
  const base = String(nv.sha256 || '');
  if (!base) throw new Error('读取新节点 sha256 失败（无法建立乐观锁）');
  await post('/api/book/node/save', {
    confirm: true,
    slug,
    node_id: chapterId,
    text: body,
    base_sha256: base,
  });
  return { slug, title, chapterId, sourceCount: usable.slice(0, 30).length };
}

/** slug 生成（与 context_banners.makeSlug 同口径：ASCII 化 + 时间戳后缀）。 */
export function makeSlug(seed: string): string {
  const ascii = seed
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 24);
  const stamp = Date.now().toString(36).slice(-4);
  return ascii ? `${ascii}-${stamp}` : `draft-${stamp}`;
}
