/**
 * `#material` 非模态右侧悬浮阅读与工作流抽屉（Reading Folio，方案 B §4.4）：
 * - 默认 `540px` 右缘滑出覆层（不改变中栏 3 列卡片宽度，左侧露出卡片可继续点选）；支持 `W` 宽屏精读（74%）
 * - Sticky 顶栏仅保留 3 高频动作（收藏/已读/创作篮）+ 精读切换 + `⋯` 收纳低频/危险操作
 * - 弹性全高阅读画布：StoryBible 卡结构化档案展示（折叠 YAML），普通文档支持宋体/划词高亮
 * - 底部 3-Tab 检查器（AI 提炼与标签 | 血统与评分 | 集合与高亮），面板切换 0ms 且无重复请求
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import { stagingTray } from '../../core/staging_tray';
import type { HighlightsHandle } from '../material_highlights_model';
import type {
  FacetCollectionItem,
  MaterialApiClient,
  MaterialDetailResponse,
  MaterialItem,
  MaterialTriage,
} from './api';
import { TYPE_LABELS } from './row';
import {
  formatSourceLabel,
  isStoryBibleItem,
  parseStoryBibleDossier,
  shouldShowLicense,
} from './sanitize';
import { normalizeTagName } from './store';

const SCORE_DIMS: ReadonlyArray<[string, keyof NonNullable<MaterialItem['score_breakdown']>, number]> = [
  ['深度', 'depth', 40],
  ['独特', 'uniqueness', 30],
  ['可读', 'readability', 20],
  ['适配', 'adaptability', 10],
];

export type InspectorTab = 'ai' | 'lineage' | 'coll';

export interface DrawerCallbacks {
  api: MaterialApiClient;
  getCollections: () => FacetCollectionItem[];
  onClose: () => void;
  onSelectMaterial: (id: string) => void;
  onTriage: (id: string, changes: Partial<MaterialTriage>) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  onFilterTag: (tag: string) => void;
  onOpenLightbox: (id: string) => void;
  onDraft: (uri: string) => Promise<void>;
  onCollectionChanged: () => Promise<void>;
  onRefined: (mat?: MaterialItem) => Promise<void>;
  onToggleWide?: () => boolean;
}

export interface MaterialDrawerHandle {
  open(id: string): Promise<void>;
  close(): void;
  isOpen(): boolean;
  currentId(): string;
  repaintItem(item: MaterialItem): void;
  destroy(): void;
}

function extractMaterial(d: MaterialDetailResponse): MaterialItem | null {
  if (d.material && d.material.id) return d.material;
  if (d.id && d.type) return d as unknown as MaterialItem;
  return null;
}

function renderScoreBars(m: MaterialItem): string {
  const b = m.score_breakdown;
  if (!b || b.depth == null) return '<p class="ms-mat2-hint">暂无四维评分明细。</p>';
  return (
    '<div class="ms-mat2-scores">' +
    SCORE_DIMS.map(([label, key, max]) => {
      const val = Number(b[key] ?? 0);
      const pct = Math.max(0, Math.min(100, Math.round((val / max) * 100)));
      return (
        `<div class="ms-mat2-sbar"><span>${label}</span>` +
        `<span class="ms-mat2-strack"><i style="width:${pct}%"></i></span>` +
        `<span>${val}/${max}</span></div>`
      );
    }).join('') +
    '</div>'
  );
}

function renderLineage(m: MaterialItem): string {
  const refs = m.references ?? [];
  if (!refs.length) return '<p class="ms-mat2-hint">血统：原始入库资产</p>';
  return (
    `<div class="ms-mat2-lineage"><span class="badge">${escHtml(m.id)}</span>` +
    refs
      .map((r) =>
        `<span class="ms-mat2-hint"> ← ${escHtml(r.op || 'ref')} </span>` +
        (r.deleted
          ? '<span class="badge fail">素材已删</span>'
          : `<button type="button" class="btn btn-ghost ms-mat2-link-btn" data-m2-dact="jump" data-id="${escHtml(r.from_id)}">${escHtml(r.from_id)}</button>`),
      )
      .join('') +
    '</div>'
  );
}

export function createMaterialDrawer(
  drawerEl: HTMLElement,
  cb: DrawerCallbacks,
): MaterialDrawerHandle {
  let activeId = '';
  let detailData: MaterialDetailResponse | null = null;
  let currentMat: MaterialItem | null = null;
  let rawMode = false;
  let serifMode = true;
  let wideMode = false;
  let moreOpen = false;
  let inspectorTab: InspectorTab = 'ai';
  let deleteArmed = false;
  let suggestState: {
    id: string;
    status: 'idle' | 'loading' | 'ready' | 'empty' | 'error';
    tags: string[];
    existing: string[];
    selected: Set<string>;
    cacheHit?: boolean;
  } = { id: '', status: 'idle', tags: [], existing: [], selected: new Set() };
  let refineState: { status: 'idle' | 'loading' | 'preview'; text: string } = {
    status: 'idle',
    text: '',
  };
  let highlightsHandle: HighlightsHandle | null = null;
  let loadSeq = 0;

  const unmountHighlights = (): void => {
    highlightsHandle?.destroy();
    highlightsHandle = null;
  };

  const mountHighlights = async (mat: MaterialItem): Promise<void> => {
    unmountHighlights();
    const bodyHost = drawerEl.querySelector<HTMLElement>('[data-m2-hl-body]');
    const listHost = drawerEl.querySelector<HTMLElement>('[data-m2-hl-list]');
    if (!bodyHost || !listHost) return;
    try {
      const hub = await import('../d1_panels');
      const hlMod = await hub.loadMaterialHighlights();
      if (activeId !== mat.id || !drawerEl.isConnected) return;
      highlightsHandle = hlMod.mountMaterialHighlights(bodyHost, listHost, {
        materialId: () => activeId,
        parentTitle: () => mat.title || mat.origin?.title || mat.id,
      });
    } catch {
      // 高亮模块不可用时静默降级
    }
  };

  const paintRenderFrame = async (mat: MaterialItem, full = false): Promise<void> => {
    const slot = drawerEl.querySelector<HTMLElement>('[data-m2-render-slot]');
    if (!slot) return;
    slot.innerHTML = '<p class="ms-mat2-hint">正在渲染正文…</p>';
    try {
      const res = await cb.api.fetchRender(mat.id, full, { abortKey: 'mat2:render' });
      if (activeId !== mat.id) return;
      if (res.html) {
        slot.innerHTML =
          `<iframe class="ms-mat2-iframe" sandbox srcdoc="${escHtml(res.html)}"></iframe>` +
          (res.truncated && !full
            ? `<div class="ms-mat2-render-more"><button type="button" class="btn btn-ghost" data-m2-dact="render-full">加载全部（共 ${(res.chars ?? 0).toLocaleString()} 字）</button></div>`
            : '');
      } else {
        slot.innerHTML = `<pre class="ms-mat2-pre${serifMode ? ' is-serif' : ''}">${escHtml(res.plain || mat.payload?.text || '（无正文）')}</pre>`;
      }
    } catch (err) {
      if (isAbortError(err)) return;
      slot.innerHTML = `<pre class="ms-mat2-pre${serifMode ? ' is-serif' : ''}">${escHtml(mat.payload?.text || mat.origin?.uri || '（渲染失败）')}</pre>`;
    }
  };

  const renderSuggestBlock = (mat: MaterialItem): string => {
    if (suggestState.id !== mat.id) {
      suggestState = { id: mat.id, status: 'idle', tags: [], existing: [], selected: new Set() };
    }
    if (suggestState.status === 'loading') {
      return '<p class="ms-mat2-hint">正在分析建议标签…</p>';
    }
    if (suggestState.status === 'empty') {
      return '<span class="ms-mat2-hint">暂无新标签建议</span>';
    }
    if (suggestState.status === 'ready') {
      const chips = suggestState.tags
        .map((t) => {
          const exists = suggestState.existing.includes(t) || (mat.triage?.tags ?? []).includes(t);
          if (exists) {
            return `<button type="button" class="ms-mat2-tag is-disabled" disabled>${escHtml(t)}（已有）</button>`;
          }
          const on = suggestState.selected.has(t);
          return `<button type="button" class="ms-mat2-tag${on ? ' is-selected' : ''}" data-m2-dact="toggle-sug" data-tag="${escHtml(t)}">${on ? '✓ ' : '+ '}${escHtml(t)}</button>`;
        })
        .join('');
      return (
        `<div class="ms-mat2-tags">${chips}</div>` +
        `<button type="button" class="btn btn-primary" data-m2-dact="adopt-sug"${suggestState.selected.size ? '' : ' disabled'}>采纳所选 (${suggestState.selected.size})</button>`
      );
    }
    return '<button type="button" class="btn" data-m2-dact="get-sug">✦ 获取 AI 标签建议</button>';
  };

  const renderRefineBlock = (): string => {
    if (refineState.status === 'idle') {
      return '<button type="button" class="btn" data-m2-dact="refine">✦ 生成 AI 摘要预览</button>';
    }
    if (refineState.status === 'loading') {
      return '<p class="ms-mat2-hint">AI 摘要起草中（preview 零落盘）…</p>';
    }
    return (
      `<div class="ms-mat2-refine">` +
      `<div class="ms-mat2-sec-t">AI 摘要预览（可编辑；放弃不落盘）</div>` +
      `<textarea class="input ms-mat2-textarea" rows="5" data-m2-refine-area>${escHtml(refineState.text)}</textarea>` +
      `<div class="ms-mat2-acts">` +
      `<button type="button" class="btn btn-primary" data-m2-dact="refine-adopt">存为衍生素材</button>` +
      `<button type="button" class="btn btn-ghost" data-m2-dact="refine-drop">放弃</button>` +
      `</div></div>`
    );
  };

  const renderCanvas = (mat: MaterialItem): string => {
    const payload = mat.payload ?? {};
    const meta = payload.meta ?? {};
    const origin = mat.origin ?? {};

    if (mat.type === 'image') {
      const fullImgUrl = `/api/materials/file?id=${encodeURIComponent(mat.id)}&variant=full`;
      return (
        `<img class="ms-mat2-dmedia" src="${escHtml(fullImgUrl)}" alt="">` +
        `<div class="ms-mat2-acts"><button type="button" class="btn" data-m2-dact="lightbox">灯箱查看大图</button></div>`
      );
    }
    if (mat.type === 'video' && (payload.local_path || payload.url || origin.uri)) {
      const poster = meta.poster ? `/media/${meta.poster}` : '';
      const src = payload.local_path ? `/media/${payload.local_path}` : (payload.url || origin.uri || '');
      return `<video class="ms-mat2-dmedia" controls preload="metadata"${poster ? ` poster="${escHtml(poster)}"` : ''} src="${escHtml(src)}"></video>`;
    }

    if (isStoryBibleItem(mat)) {
      const dos = parseStoryBibleDossier(mat);
      return (
        `<div class="ms-mat2-dossier">` +
        (dos.role || dos.chapters
          ? `<div><div class="ms-mat2-dossier-h">角色 / 设定定位</div><div class="ms-mat2-dossier-role">${escHtml([dos.role, dos.chapters].filter(Boolean).join(' · '))}</div></div>`
          : '') +
        `<div><div class="ms-mat2-dossier-h">核心设定摘要</div><p class="ms-mat2-dossier-p">${escHtml(dos.summary)}</p></div>` +
        (dos.progressions.length
          ? `<div><div class="ms-mat2-dossier-h">阶段演变轨迹</div>${dos.progressions
              .map((p) => `<div class="ms-mat2-prog"><b>${escHtml(p.stage)}</b><span>${escHtml(p.desc)}</span></div>`)
              .join('')}</div>`
          : '') +
        (dos.quotes.length
          ? `<div><div class="ms-mat2-dossier-h">原文关键引证</div>${dos.quotes
              .map((q) => `<blockquote class="ms-mat2-quote">${escHtml(q)}</blockquote>`)
              .join('')}</div>`
          : '') +
        `<details class="ms-mat2-yaml-fold"><summary>▸ 查看原始设定正文 / YAML</summary><pre class="ms-mat2-pre">${escHtml(dos.rawText)}</pre></details>` +
        `</div>`
      );
    }

    const bodyText = payload.text || payload.excerpt || meta.summary || origin.uri || '（无正文内容）';
    const chars = payload.chars ?? bodyText.length;
    return (
      `<div class="ms-mat2-body-bar">` +
      `<div class="ms-mat2-body-bar-l">` +
      `<button type="button" class="chip${!rawMode ? ' is-active' : ''}" data-m2-dact="view-rendered">排版精读</button>` +
      `<button type="button" class="chip${rawMode ? ' is-active' : ''}" data-m2-dact="view-raw">纯文本（划词高亮）</button>` +
      (rawMode ? `<button type="button" class="chip${serifMode ? ' is-active' : ''}" data-m2-dact="toggle-serif">宋体</button>` : '') +
      `</div>` +
      `<span class="badge">${chars.toLocaleString()} 字</span>` +
      `</div>` +
      (rawMode
        ? `<pre class="ms-mat2-pre${serifMode ? ' is-serif' : ''}" data-m2-hl-body>${escHtml(bodyText)}</pre>`
        : `<div class="ms-mat2-render-slot" data-m2-render-slot></div>`)
    );
  };

  const paint = (): void => {
    const mat = currentMat;
    if (!mat) return;
    const tri = mat.triage ?? {};
    const origin = mat.origin ?? {};
    const payload = mat.payload ?? {};
    const meta = payload.meta ?? {};
    const tags = tri.tags ?? [];
    const cascade = detailData?.cascade ?? [];
    const related = detailData?.related ?? [];
    const colls = cb.getCollections();
    const externalUrl = meta.url || payload.url;
    const bookMeta = meta.book;
    const srcLabel = formatSourceLabel(origin.source_id);
    const licHtml = shouldShowLicense(mat.license) ? `<span class="badge">${escHtml(mat.license!)}</span>` : '';

    const tagsHtml =
      `<div class="ms-mat2-tags">` +
      tags
        .map(
          (t) =>
            `<span class="ms-mat2-tag"><button type="button" class="ms-mat2-tag-btn" data-m2-dact="filter-tag" data-tag="${escHtml(t)}">#${escHtml(t)}</button>` +
            `<button type="button" class="ms-mat2-tag-x" data-m2-dact="rm-tag" data-tag="${escHtml(t)}" aria-label="移除标签 ${escHtml(t)}">×</button></span>`,
        )
        .join('') +
      `<input class="input ms-mat2-tag-in" maxlength="24" placeholder="+ 回车添标签" data-m2-tag-in>` +
      `</div>`;

    const relatedHtml = related.length
      ? `<div class="ms-mat2-sec-t">语义相关 Top-${related.length}</div>` +
        related
          .map(
            (r) =>
              `<button type="button" class="ms-mat2-rel-item" data-m2-dact="jump" data-id="${escHtml(r.id)}">` +
              `<span>${escHtml(r.title || r.id)}</span>` +
              (typeof r.similarity === 'number' ? `<span class="badge">${Math.round(r.similarity * 100)}%</span>` : '') +
              `</button>`,
          )
          .join('')
      : '';

    const collCheckHtml = colls.length
      ? colls
          .map((c) => {
            const has = (c.member_ids ?? []).includes(mat.id);
            return (
              `<label class="ms-mat2-coll-chk">` +
              `<input type="checkbox" class="ms-mat2-chk" data-m2-coll-chk="${escHtml(c.id)}"${has ? ' checked' : ''}>` +
              `<i class="ms-mat2-dot" style="background:var(--${escHtml(c.color || 'indigo')},var(--ink-2))"></i>` +
              `<span>${escHtml(c.name)} (${c.active_member_count})</span></label>`
            );
          })
          .join('')
      : '<p class="ms-mat2-hint">暂无手工集合，可在左侧「+ 新建」。</p>';

    drawerEl.innerHTML =
      `<div class="ms-mat2-dhead">` +
      `<div class="ms-mat2-dhead-top">` +
      `<h2 class="ms-mat2-dtitle">${tri.starred ? '★ ' : ''}${escHtml(mat.title || origin.title || origin.uri || mat.id)}</h2>` +
      `<button type="button" class="btn btn-ghost" data-m2-dact="close" aria-label="关闭详情">✕</button>` +
      `</div>` +
      `<div class="ms-mat2-dmeta">` +
      `<span class="badge">${escHtml(TYPE_LABELS[mat.type] || mat.type)}</span>` +
      `<span class="badge">${escHtml(srcLabel)}</span>` +
      (bookMeta?.name
        ? `<a class="badge" href="#books?search=${encodeURIComponent(bookMeta.name)}">《${escHtml(bookMeta.name)}》${bookMeta.chapter_index ? ` · 第${bookMeta.chapter_index}章` : ''}</a>`
        : '') +
      licHtml +
      (mat.fetched_at ? `<span>${escHtml(String(mat.fetched_at).replace('T', ' ').slice(0, 16))}</span>` : '') +
      `</div>` +
      `<div class="ms-mat2-dacts-bar">` +
      `<div class="ms-mat2-acts">` +
      `<button type="button" class="btn" data-m2-dact="star">${tri.starred ? '★ 已收藏' : '☆ 收藏'}</button>` +
      `<button type="button" class="btn" data-m2-dact="read">${tri.read ? '标未读' : '✓ 标已读'}</button>` +
      `<button type="button" class="btn" data-m2-dact="tray">🧺 创作篮</button>` +
      `</div>` +
      `<div class="ms-mat2-acts">` +
      `<button type="button" class="btn btn-ghost" data-m2-dact="wide" title="宽屏精读 (W)">${wideMode ? '⤡ 还原' : '⤢ 精读'}</button>` +
      `<button type="button" class="btn btn-ghost" data-m2-dact="more-toggle" aria-label="更多操作">⋯</button>` +
      `</div>` +
      `<div class="ms-mat2-dmore" data-m2-dmore${moreOpen ? '' : ' hidden'}>` +
      (mat.type === 'text' && origin.uri
        ? `<button type="button" data-m2-dact="draft"${mat.drafted ? ' disabled' : ''}>${mat.drafted ? '已生成骨架' : '生成文章骨架'}</button>`
        : '') +
      (externalUrl ? `<a class="ms-mat2-dmore-link" href="${escHtml(externalUrl)}" target="_blank" rel="noopener">查看来源网页 ↗</a>` : '') +
      `<button type="button" data-m2-dact="toggle-enabled">${tri.enabled === false ? '恢复启用' : '暂停参与检索'}</button>` +
      `<button type="button" class="is-danger" data-m2-dact="delete">${deleteArmed ? '❗ 再次点击确认删除（墓碑）' : '删除素材'}</button>` +
      `</div>` +
      `</div>` +
      `</div>` +
      `<div class="ms-mat2-dcanvas">${renderCanvas(mat)}</div>` +
      `<div class="ms-mat2-insp">` +
      `<div class="ms-mat2-insp-tabs" role="tablist">` +
      `<button type="button" class="ms-mat2-insp-tab${inspectorTab === 'ai' ? ' is-active' : ''}" data-m2-dtab="ai">AI 提炼与标签</button>` +
      `<button type="button" class="ms-mat2-insp-tab${inspectorTab === 'lineage' ? ' is-active' : ''}" data-m2-dtab="lineage">血统与评分</button>` +
      `<button type="button" class="ms-mat2-insp-tab${inspectorTab === 'coll' ? ' is-active' : ''}" data-m2-dtab="coll">集合与高亮</button>` +
      `</div>` +
      `<div class="ms-mat2-insp-panel" data-m2-dpanel="ai"${inspectorTab === 'ai' ? '' : ' hidden'}>` +
      tagsHtml +
      `<div class="ms-mat2-acts">${renderSuggestBlock(mat)}${refineState.status === 'idle' ? renderRefineBlock() : ''}</div>` +
      (refineState.status !== 'idle' ? renderRefineBlock() : '') +
      `</div>` +
      `<div class="ms-mat2-insp-panel" data-m2-dpanel="lineage"${inspectorTab === 'lineage' ? '' : ' hidden'}>` +
      renderScoreBars(mat) +
      renderLineage(mat) +
      (cascade.length ? `<p class="ms-mat2-hint">被 ${cascade.length} 条衍生素材引用（删除不级联删）</p>` : '') +
      relatedHtml +
      `</div>` +
      `<div class="ms-mat2-insp-panel" data-m2-dpanel="coll"${inspectorTab === 'coll' ? '' : ' hidden'}>` +
      `<div class="ms-mat2-coll-list">${collCheckHtml}</div>` +
      `<div data-m2-hl-list></div>` +
      `</div>` +
      `</div>`;

    if (mat.type !== 'image' && mat.type !== 'video' && !isStoryBibleItem(mat)) {
      if (rawMode) {
        void mountHighlights(mat);
      } else {
        unmountHighlights();
        void paintRenderFrame(mat, false);
      }
    } else {
      unmountHighlights();
    }
  };

  const onClick = (ev: Event): void => {
    const target = ev.target as HTMLElement | null;
    if (!target) return;

    const tabBtn = target.closest<HTMLElement>('[data-m2-dtab]');
    if (tabBtn) {
      inspectorTab = (tabBtn.getAttribute('data-m2-dtab') as InspectorTab) || 'ai';
      paint();
      return;
    }

    if (moreOpen && !target.closest('[data-m2-dmore]') && !target.closest('[data-m2-dact="more-toggle"]')) {
      moreOpen = false;
      const box = drawerEl.querySelector<HTMLElement>('[data-m2-dmore]');
      if (box) box.hidden = true;
    }

    const btn = target.closest<HTMLElement>('[data-m2-dact]');
    if (!btn || !currentMat) return;
    const act = btn.getAttribute('data-m2-dact');
    const mat = currentMat;

    if (act === 'close') {
      close();
      cb.onClose();
    } else if (act === 'more-toggle') {
      moreOpen = !moreOpen;
      const box = drawerEl.querySelector<HTMLElement>('[data-m2-dmore]');
      if (box) box.hidden = !moreOpen;
    } else if (act === 'wide') {
      wideMode = cb.onToggleWide ? cb.onToggleWide() : !wideMode;
      paint();
    } else if (act === 'star') {
      void cb.onTriage(mat.id, { starred: !mat.triage?.starred });
    } else if (act === 'read') {
      void cb.onTriage(mat.id, { read: !mat.triage?.read });
    } else if (act === 'toggle-enabled') {
      moreOpen = false;
      void cb.onTriage(mat.id, { enabled: mat.triage?.enabled === false });
    } else if (act === 'lightbox') {
      cb.onOpenLightbox(mat.id);
    } else if (act === 'tray') {
      stagingTray.add({
        id: `mat:${mat.id}`,
        kind: 'material',
        title: mat.title || mat.origin?.title || mat.id,
        subtitle: mat.type,
        ref: { materialId: mat.id, mtype: mat.type },
      });
      showToast('已放入创作篮', 'ok');
    } else if (act === 'draft' && mat.origin?.uri) {
      moreOpen = false;
      void cb.onDraft(mat.origin.uri);
    } else if (act === 'view-rendered') {
      rawMode = false;
      paint();
    } else if (act === 'view-raw') {
      rawMode = true;
      paint();
    } else if (act === 'toggle-serif') {
      serifMode = !serifMode;
      paint();
    } else if (act === 'render-full') {
      void paintRenderFrame(mat, true);
    } else if (act === 'jump') {
      const nextId = btn.getAttribute('data-id') ?? '';
      if (nextId) cb.onSelectMaterial(nextId);
    } else if (act === 'filter-tag') {
      const tag = btn.getAttribute('data-tag') ?? '';
      if (tag) cb.onFilterTag(tag);
    } else if (act === 'rm-tag') {
      const tag = btn.getAttribute('data-tag') ?? '';
      const nextTags = (mat.triage?.tags ?? []).filter((t) => t !== tag);
      void cb.onTriage(mat.id, { tags: nextTags });
    } else if (act === 'get-sug') {
      suggestState = { id: mat.id, status: 'loading', tags: [], existing: [], selected: new Set() };
      paint();
      void cb.api
        .requestTagsSuggest(mat.id)
        .then((res) => {
          if (activeId !== mat.id) return;
          const tags = res.tags ?? [];
          suggestState = {
            id: mat.id,
            status: tags.length ? 'ready' : 'empty',
            tags,
            existing: res.existing ?? [],
            selected: new Set(),
            cacheHit: res.cache_hit,
          };
          paint();
        })
        .catch((err: unknown) => {
          if (activeId !== mat.id) return;
          suggestState = { id: mat.id, status: 'error', tags: [], existing: [], selected: new Set() };
          paint();
          showToast(`获取建议失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        });
    } else if (act === 'toggle-sug') {
      const tag = btn.getAttribute('data-tag') ?? '';
      if (!tag) return;
      if (suggestState.selected.has(tag)) suggestState.selected.delete(tag);
      else suggestState.selected.add(tag);
      paint();
    } else if (act === 'adopt-sug') {
      const base = (mat.triage?.tags ?? []).slice();
      for (const t of suggestState.selected) {
        if (!base.includes(t)) base.push(t);
      }
      suggestState = { id: mat.id, status: 'idle', tags: [], existing: [], selected: new Set() };
      void cb.onTriage(mat.id, { tags: base.slice(0, 12) });
    } else if (act === 'refine') {
      refineState = { status: 'loading', text: '' };
      paint();
      void cb.api
        .requestRefinePreview(mat.id)
        .then((res) => {
          if (activeId !== mat.id) return;
          refineState = { status: 'preview', text: res.text ?? '' };
          paint();
        })
        .catch((err: unknown) => {
          if (activeId !== mat.id) return;
          refineState = { status: 'idle', text: '' };
          paint();
          showToast(`AI 摘要失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        });
    } else if (act === 'refine-drop') {
      refineState = { status: 'idle', text: '' };
      paint();
      showToast('已放弃（零落盘）', 'ok');
    } else if (act === 'refine-adopt') {
      const area = drawerEl.querySelector<HTMLTextAreaElement>('[data-m2-refine-area]');
      const text = area?.value ?? refineState.text;
      void cb.api
        .adoptRefine(mat.id, text)
        .then((res) => {
          refineState = { status: 'idle', text: '' };
          showToast('已存为衍生素材', 'ok');
          return cb.onRefined(res.material);
        })
        .catch((err: unknown) => {
          showToast(`采纳失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        });
    } else if (act === 'delete') {
      if (!deleteArmed) {
        deleteArmed = true;
        paint();
        return;
      }
      deleteArmed = false;
      moreOpen = false;
      void cb.onDelete(mat.id);
    }
  };

  const onKeydown = (ev: KeyboardEvent): void => {
    if (ev.isComposing || ev.keyCode === 229) return;
    const inp = (ev.target as HTMLElement | null)?.closest<HTMLInputElement>('[data-m2-tag-in]');
    if (!inp || ev.key !== 'Enter' || !currentMat) return;
    ev.preventDefault();
    const norm = normalizeTagName(inp.value);
    inp.value = '';
    if (!norm) return;
    const curTags = currentMat.triage?.tags ?? [];
    if (curTags.includes(norm)) {
      showToast('标签已存在', 'info');
      return;
    }
    if (curTags.length >= 12) {
      showToast('已达 12 个标签上限', 'err');
      return;
    }
    void cb.onTriage(currentMat.id, { tags: curTags.concat([norm]) });
  };

  const onChange = (ev: Event): void => {
    const chk = (ev.target as HTMLElement | null)?.closest<HTMLInputElement>('[data-m2-coll-chk]');
    const mat = currentMat;
    if (!chk || !mat) return;
    const cid = chk.getAttribute('data-m2-coll-chk') || '';
    if (!cid) return;
    const col = cb.getCollections().find((c) => c.id === cid);
    const existing = col?.member_ids ?? [];
    const nextMembers = chk.checked
      ? existing.includes(mat.id) ? existing : existing.concat([mat.id])
      : existing.filter((id) => id !== mat.id);
    void cb.api
      .mutateCollection({ action: chk.checked ? 'add' : 'remove', id: cid, member_ids: nextMembers })
      .then(() => {
        showToast(chk.checked ? `已加入集合「${col?.name || cid}」` : `已移出集合「${col?.name || cid}」`, 'ok');
        return cb.onCollectionChanged();
      })
      .catch((err: unknown) => {
        showToast(`更新集合失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      });
  };

  drawerEl.addEventListener('click', onClick);
  drawerEl.addEventListener('keydown', onKeydown);
  drawerEl.addEventListener('change', onChange);

  const close = (): void => {
    activeId = '';
    detailData = null;
    currentMat = null;
    deleteArmed = false;
    moreOpen = false;
    refineState = { status: 'idle', text: '' };
    unmountHighlights();
    drawerEl.hidden = true;
    drawerEl.innerHTML = '';
  };

  return {
    async open(id: string): Promise<void> {
      const seq = ++loadSeq;
      activeId = id;
      deleteArmed = false;
      moreOpen = false;
      rawMode = false;
      refineState = { status: 'idle', text: '' };
      drawerEl.hidden = false;
      drawerEl.innerHTML =
        '<div class="ms-mat2-dhead"><div class="ms-mat2-dhead-top"><h2 class="ms-mat2-dtitle">加载详情…</h2>' +
        '<button type="button" class="btn btn-ghost" data-m2-dact="close">✕</button></div></div>' +
        '<div class="ms-mat2-dcanvas"><p class="ms-mat2-hint">正在按需读取完整正文…</p></div>';
      try {
        const res = await cb.api.fetchDetail(id, { abortKey: 'mat2:detail' });
        if (seq !== loadSeq || activeId !== id) return;
        detailData = res;
        currentMat = extractMaterial(res);
        if (!currentMat) {
          drawerEl.innerHTML = '<div class="ms-mat2-dcanvas"><p class="ms-mat2-hint">素材不存在或已删除</p></div>';
          return;
        }
        paint();
      } catch (err) {
        if (isAbortError(err) || seq !== loadSeq) return;
        drawerEl.innerHTML =
          `<div class="ms-mat2-dhead"><div class="ms-mat2-dhead-top"><h2 class="ms-mat2-dtitle">加载失败</h2>` +
          `<button type="button" class="btn btn-ghost" data-m2-dact="close">✕</button></div></div>` +
          `<div class="ms-mat2-dcanvas"><p class="ms-mat2-hint">${escHtml(err instanceof Error ? err.message : String(err))}</p></div>`;
      }
    },
    close,
    isOpen: () => !drawerEl.hidden && Boolean(activeId),
    currentId: () => activeId,
    repaintItem(item: MaterialItem): void {
      if (activeId !== item.id || !currentMat) return;
      currentMat = { ...currentMat, ...item, triage: { ...(currentMat.triage ?? {}), ...(item.triage ?? {}) } };
      paint();
    },
    destroy(): void {
      close();
      drawerEl.removeEventListener('click', onClick);
      drawerEl.removeEventListener('keydown', onKeydown);
      drawerEl.removeEventListener('change', onChange);
    },
  };
}
