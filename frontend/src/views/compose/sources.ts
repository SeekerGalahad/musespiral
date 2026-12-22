/**
 * `#compose` 左栏：已入池可读素材卡（自带 `×` 移除与章节筛选）、三源供给池
 * （✦ 我的素材 / 发现候选 / 🧺 创作篮 `stagingTray` 直通）、手动路径添加、
 * 文风人设（VOICE.md）与三色真实字符预算仪表。
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import { stagingTray, type TrayItem } from '../../core/staging_tray';
import type {
  ComposeApiClient,
  ComposeSessionDetail,
  DiscoverCandidate,
  MyMaterialCandidate,
} from './api';
import {
  computeBudgetStats,
  isEligibleMyMaterial,
  type MaterialMeta,
  personaOptions,
  resolveSourceLabel,
  type SupplyTab,
} from './store';

export interface SourcesControllerDeps {
  api: ComposeApiClient;
  getDetail: () => ComposeSessionDetail | null;
  getSlug: () => string;
  getEpoch: () => number;
  isDisposed: () => boolean;
  getDiscoverList: () => DiscoverCandidate[];
  getMetaMap: () => Map<string, MaterialMeta>;
  getKnownSections: () => Record<string, string[]>;
  getPathByName: () => Record<string, string>;
  onReload: (slug: string) => Promise<void>;
}

export interface SourcesController {
  render(): void;
  seedMetaFromLists(): void;
  destroy(): void;
}

function trayMaterialId(item: TrayItem): string {
  const ref = item.ref ?? {};
  const raw = String(ref.materialId ?? ref.material_id ?? item.id ?? '');
  return raw.startsWith('mat:') ? raw.slice(4) : raw;
}

export function createSourcesController(
  host: HTMLElement,
  deps: SourcesControllerDeps,
): SourcesController {
  let supplyTab: SupplyTab = 'mine';
  let myMatQuery = '';
  let myMatList: MyMaterialCandidate[] = [];
  let myMatLoaded = false;
  let myMatFail = '';
  let myMatTimer: ReturnType<typeof setTimeout> | null = null;
  let myMatGen = 0;
  let showAllDiscover = false;
  const openSectionCards = new Set<string>();
  const resolvedIds = new Set<string>();

  host.innerHTML =
    `<div class="ms-cm2-left-scroll">` +
    `<div class="ms-cm2-lsec">` +
    `<div class="ms-cm2-sec-head">` +
    `<span>已入池素材 <span class="tnum" data-cm2-pool-cnt>(0)</span></span>` +
    `<a class="btn btn-ghost btn-sm" href="#material" title="浏览素材库">素材库 ⟶</a>` +
    `</div>` +
    `<div data-cm2-sources></div>` +
    `</div>` +
    `<div class="ms-cm2-lsec">` +
    `<div class="ms-cm2-seg" data-cm2-stabs></div>` +
    `<div data-cm2-pool></div>` +
    `</div>` +
    `<div class="ms-cm2-manual-row">` +
    `<input class="input" data-cm2-add-path placeholder="手动添加：素材路径">` +
    `<button type="button" class="btn btn-sm" data-cm2-add-btn>加入</button>` +
    `</div>` +
    `</div>` +
    `<div class="ms-cm2-left-foot">` +
    `<div class="ms-cm2-persona">` +
    `<label for="ms-cm2-persona-sel">文风人设</label>` +
    `<select class="input" id="ms-cm2-persona-sel" data-cm2-persona></select>` +
    `</div>` +
    `<div data-cm2-budget></div>` +
    `</div>`;

  const poolCntEl = host.querySelector<HTMLElement>('[data-cm2-pool-cnt]')!;
  const sourcesEl = host.querySelector<HTMLElement>('[data-cm2-sources]')!;
  const stabsEl = host.querySelector<HTMLElement>('[data-cm2-stabs]')!;
  const poolEl = host.querySelector<HTMLElement>('[data-cm2-pool]')!;
  const addPathInput = host.querySelector<HTMLInputElement>('[data-cm2-add-path]')!;
  const addPathBtn = host.querySelector<HTMLButtonElement>('[data-cm2-add-btn]')!;
  const personaSelect = host.querySelector<HTMLSelectElement>('[data-cm2-persona]')!;
  const budgetEl = host.querySelector<HTMLElement>('[data-cm2-budget]')!;

  const seedMetaFromLists = (): void => {
    const map = deps.getMetaMap();
    for (const m of myMatList) {
      const title = String(m.title || m.origin?.title || '').trim();
      const chars = m.payload?.text?.length || m.preview?.length || undefined;
      if (m.id && title) {
        const meta: MaterialMeta = { title, chars, sourceLabel: '我的素材' };
        map.set(m.id, meta);
        map.set(`material://${m.id}`, meta);
      }
    }
    for (const d of deps.getDiscoverList()) {
      const nm = String(d.path).split('/').pop() || d.path;
      const title = String(d.title || nm).trim();
      if (title) {
        const meta: MaterialMeta = { title, sourceLabel: '知识库' };
        map.set(d.path, meta);
        map.set(nm, meta);
      }
    }
    for (const it of stagingTray.list()) {
      const mid = trayMaterialId(it);
      if (mid && it.title) {
        const meta: MaterialMeta = { title: it.title, sourceLabel: '创作篮' };
        if (!map.has(mid)) map.set(mid, meta);
        if (!map.has(`material://${mid}`)) map.set(`material://${mid}`, meta);
      }
    }
  };

  const addedSet = (): Set<string> => new Set((deps.getDetail()?.sources ?? []).map((s) => s.path));

  const renderSupply = (): void => {
    const added = addedSet();
    const trayItems = stagingTray.list().filter((it) => it.kind === 'material' || it.kind === 'chapter' || it.kind === 'book');
    stabsEl.innerHTML =
      `<button type="button" class="${supplyTab === 'mine' ? 'is-active' : ''}" data-pool-tab="mine">✦ 我的</button>` +
      `<button type="button" class="${supplyTab === 'disc' ? 'is-active' : ''}" data-pool-tab="disc">发现</button>` +
      `<button type="button" class="${supplyTab === 'tray' ? 'is-active' : ''}" data-pool-tab="tray">🧺 篮 <span class="tnum">${trayItems.length}</span></button>`;

    if (supplyTab === 'mine') {
      const eligible = myMatList.filter(isEligibleMyMaterial).slice(0, 20);
      const listHtml = myMatFail
        ? `<div class="ms-cm2-err">我的素材加载失败：${escHtml(myMatFail)} <button type="button" class="btn btn-sm" data-mine-retry>重试</button></div>`
        : eligible.length
          ? eligible
              .map((m) => {
                const vp = `material://${m.id}`;
                const title = String(m.title || m.origin?.title || m.id);
                const badgeCls = (m.score ?? 0) >= 80 ? 'pass' : 'queued';
                return (
                  `<div class="ms-cm2-pool-row">` +
                  `<span class="badge ${badgeCls} tnum">${m.score == null ? '—' : m.score}</span>` +
                  `<span class="ms-cm2-pool-t" title="${escHtml(title)}">${escHtml(title)}</span>` +
                  (added.has(vp)
                    ? `<button type="button" class="btn btn-sm mat-del" data-cm2-mtrm="${escHtml(m.id)}">移出</button>`
                    : `<button type="button" class="btn btn-sm" data-cm2-mtadd="${escHtml(m.id)}">加入</button>`) +
                  `</div>`
                );
              })
              .join('')
          : `<p class="ms-cm2-hint">${
              myMatQuery
                ? `素材库未命中「${escHtml(myMatQuery)}」`
                : myMatLoaded
                  ? '素材库暂无带正文的素材——可先去素材库采集。'
                  : '加载我的素材中…'
            }</p>`;

      const existingInput = poolEl.querySelector<HTMLInputElement>('[data-mine-q]');
      if (existingInput) {
        const listHost = poolEl.querySelector<HTMLElement>('[data-mine-list]');
        if (listHost) listHost.innerHTML = listHtml;
        return;
      }
      poolEl.innerHTML =
        `<div style="margin:6px 0"><input class="input" data-mine-q placeholder="搜我的素材（标题/正文）…" value="${escHtml(myMatQuery)}" style="width:100%"></div>` +
        `<div data-mine-list>${listHtml}</div>`;
      return;
    }

    if (supplyTab === 'tray') {
      if (!trayItems.length) {
        poolEl.innerHTML = `<p class="ms-cm2-hint">创作篮为空——在素材库或洞察中点「🧺 放入创作篮」即可一键带入此会话。</p>`;
        return;
      }
      const unadded = trayItems.filter((it) => {
        const mid = trayMaterialId(it);
        return mid && !added.has(`material://${mid}`);
      });
      const rows = trayItems
        .map((it) => {
          const mid = trayMaterialId(it);
          const vp = `material://${mid}`;
          const inPool = added.has(vp);
          return (
            `<div class="ms-cm2-pool-row">` +
            `<span class="badge indigo">${escHtml(it.kind === 'chapter' ? '章' : '材')}</span>` +
            `<span class="ms-cm2-pool-t" title="${escHtml(it.title)}">${escHtml(it.title)}</span>` +
            (inPool
              ? `<button type="button" class="btn btn-sm mat-del" data-cm2-mtrm="${escHtml(mid)}">移出</button>`
              : `<button type="button" class="btn btn-sm" data-cm2-mtadd="${escHtml(mid)}">加入</button>`) +
            `</div>`
          );
        })
        .join('');
      poolEl.innerHTML =
        `<div class="ms-cm2-tray-top">` +
        `<span class="ms-cm2-hint">跨页暂存 ${trayItems.length} 项</span>` +
        `<button type="button" class="btn btn-sm" data-cm2-tray-all${unadded.length ? '' : ' disabled'}>全部入池 (${unadded.length})</button>` +
        `</div>` +
        rows;
      return;
    }

    const high = deps.getDiscoverList().filter((c) => (c.score || 0) >= 80);
    const shown = showAllDiscover ? high.slice(0, 24) : high.slice(0, 6);
    const bodyHtml = shown.length
      ? shown
          .map((c) => {
            const nm = String(c.path).split('/').pop() || c.path;
            return (
              `<div class="ms-cm2-pool-row">` +
              `<span class="badge ${c.score >= 90 ? 'pass' : 'warn'} tnum">${c.score}</span>` +
              `<span class="ms-cm2-pool-t" title="${escHtml(c.path)}">${escHtml(c.title || nm)}</span>` +
              (added.has(nm)
                ? `<button type="button" class="btn btn-sm mat-del" data-cm2-rm="${escHtml(c.path)}">移出</button>`
                : `<button type="button" class="btn btn-sm" data-cm2-add="${escHtml(c.path)}">加入</button>`) +
              `</div>`
            );
          })
          .join('') +
        (high.length > 6
          ? `<button type="button" class="btn btn-ghost btn-sm" data-disc-more style="width:100%;margin-top:4px">${showAllDiscover ? '收起发现列表' : `展开全部高分候选 (${high.length})`}</button>`
          : '')
      : `<p class="ms-cm2-hint">发现引擎暂无 ≥80 候选——请切换「✦ 我的」或手动输入路径。</p>`;

    poolEl.innerHTML = bodyHtml;
  };

  const renderSourcesAndBudget = (): void => {
    const detail = deps.getDetail();
    const ss = detail?.sources ?? [];
    const slug = deps.getSlug();
    const knownSections = deps.getKnownSections();
    const pathByName = deps.getPathByName();
    const metaMap = deps.getMetaMap();

    poolCntEl.textContent = `(${ss.length})`;
    sourcesEl.innerHTML = ss.length
      ? ss
          .map((s) => {
            const info = resolveSourceLabel(s.path, metaMap);
            const known = knownSections[s.path];
            const fullPath = pathByName[s.path] ?? s.path;
            const secOpen = openSectionCards.has(s.path);
            const secSummary = known
              ? `已选 ${s.sections.length}/${known.length} 章${s.sections.length ? '' : '（全文）'}`
              : s.sections.length
                ? `已选 ${s.sections.length} 章：${s.sections.join('、')}`
                : '全文按预算节选';
            const secHtml =
              known && known.length
                ? `<div class="ms-cm2-src-secwrap">` +
                  `<button type="button" class="ms-cm2-src-sectog" data-cm2-sectog="${escHtml(s.path)}">${secOpen ? '▾' : '▸'} ${escHtml(secSummary)}</button>` +
                  (secOpen
                    ? `<div class="ms-cm2-secs">` +
                      known
                        .map(
                          (k) =>
                            `<label class="ms-cm2-sec"><input type="checkbox" data-cm2-sec="${escHtml(fullPath)}" value="${escHtml(k)}"${s.sections.includes(k) ? ' checked' : ''}>${escHtml(k)}</label>`,
                        )
                        .join('') +
                      `</div>`
                    : '') +
                  `</div>`
                : `<div class="ms-cm2-src-meta">${escHtml(secSummary)}</div>`;

            return (
              `<div class="ms-cm2-src-card">` +
              `<div class="ms-cm2-src-top">` +
              `<div class="ms-cm2-src-info">` +
              `<div class="ms-cm2-src-title" title="${escHtml(s.path)}">${escHtml(info.title)}</div>` +
              `<div class="ms-cm2-src-meta"><span>${escHtml(info.sourceLabel || '')}</span>` +
              (info.chars ? `<span class="tnum">~${info.chars.toLocaleString()}字</span>` : '') +
              `</div>` +
              `</div>` +
              `<button type="button" class="ms-cm2-src-rm" data-cm2-rmsrc="${escHtml(s.path)}" title="移出素材池" aria-label="移出 ${escHtml(info.title)}">×</button>` +
              `</div>` +
              `${secHtml}` +
              `</div>`
            );
          })
          .join('')
      : `<p class="ms-cm2-hint">尚无素材——从下方「我的素材 / 创作篮」或手动路径加入。</p>`;

    const curPersona = String(detail?.voice_persona ?? '');
    personaSelect.innerHTML = personaOptions(curPersona)
      .map(
        (o) =>
          `<option value="${escHtml(o.id)}"${o.id === curPersona ? ' selected' : ''}>${escHtml(o.label)}</option>`,
      )
      .join('');
    personaSelect.disabled = !slug;

    const b = computeBudgetStats(ss, knownSections, metaMap);
    const fillCls = b.level === 'over' ? ' over' : b.level === 'warn' ? ' warn' : '';
    const hint =
      b.level === 'over'
        ? '超出 8,000 字上限，生成时将按权重自动节选。'
        : b.level === 'warn'
          ? '接近预算上限，可展开素材仅勾选所需章节。'
          : '预算充裕，当前素材可完整注入生成。';
    budgetEl.innerHTML =
      `<div class="ms-cm2-budget-row">` +
      `<span>上下文预算</span>` +
      `<span class="tnum">${b.usedChars.toLocaleString()} / ${b.maxChars.toLocaleString()} 字 (${b.percent}%)</span>` +
      `</div>` +
      `<div class="pbar-track"><span class="pbar-fill${fillCls}" style="width:${Math.min(100, b.percent)}%"></span></div>` +
      `<p class="ms-cm2-hint">${hint}</p>`;

    void resolveAttachedMaterials(ss);
  };

  const resolveAttachedMaterials = async (ss: Array<{ path: string }>): Promise<void> => {
    if (typeof deps.api.getMaterialDetail !== 'function') return;
    const map = deps.getMetaMap();
    const missingIds: string[] = [];
    for (const s of ss) {
      if (!s.path.startsWith('material://')) continue;
      const id = s.path.slice('material://'.length);
      if (!id || map.has(id) || map.has(s.path) || resolvedIds.has(id)) continue;
      resolvedIds.add(id);
      missingIds.push(id);
    }
    if (!missingIds.length) return;
    const results = await Promise.all(
      missingIds.map(async (id) => {
        try {
          const mat = await deps.api.getMaterialDetail?.(id);
          return { id, mat };
        } catch {
          return { id, mat: null };
        }
      }),
    );
    if (deps.isDisposed()) return;
    let updated = false;
    for (const { id, mat } of results) {
      if (!mat) continue;
      const title = String(mat.title || mat.origin?.title || '').trim();
      const chars = mat.payload?.text?.length || mat.preview?.length || undefined;
      if (title) {
        const meta: MaterialMeta = { title, chars, sourceLabel: '我的素材' };
        map.set(id, meta);
        map.set(`material://${id}`, meta);
        updated = true;
      }
    }
    if (updated) renderSourcesAndBudget();
  };

  const loadMyMaterials = async (): Promise<void> => {
    const gen = ++myMatGen;
    try {
      const list = await deps.api.listMyMaterials(myMatQuery, { abortKey: 'cm2:mine' });
      if (deps.isDisposed() || gen !== myMatGen) return;
      myMatList = list;
      myMatFail = '';
      myMatLoaded = true;
      seedMetaFromLists();
      renderSourcesAndBudget();
    } catch (err) {
      if (isAbortError(err) || deps.isDisposed() || gen !== myMatGen) return;
      myMatList = [];
      myMatFail = err instanceof Error ? err.message : '服务未响应';
    }
    if (!deps.isDisposed() && gen === myMatGen && supplyTab === 'mine') renderSupply();
  };

  const addSourcePath = async (path: string, sections?: string[]): Promise<void> => {
    const slug = deps.getSlug();
    if (!slug) {
      showToast('请先新建或选择会话再加入素材', 'err');
      return;
    }
    const epoch = deps.getEpoch();
    try {
      const res = await deps.api.addSource(slug, path, sections);
      const nm = String(res.path || path).split('/').pop() || path;
      deps.getPathByName()[nm] = path;
      if (Array.isArray(res.known_sections)) deps.getKnownSections()[nm] = res.known_sections;
      addPathInput.value = '';
      showToast(`素材已入池：${nm}`, 'ok');
      if (!deps.isDisposed() && epoch === deps.getEpoch()) await deps.onReload(slug);
    } catch (err) {
      if (isAbortError(err)) return;
      showToast(`加入素材失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const addMaterialById = async (id: string, silent = false): Promise<boolean> => {
    const slug = deps.getSlug();
    if (!slug) {
      if (!silent) showToast('请先新建或选择会话再加入素材', 'err');
      return false;
    }
    try {
      const res = await deps.api.addMaterialSource(slug, id);
      deps.getPathByName()[res.path] = res.path;
      if (!silent) {
        const info = resolveSourceLabel(res.path, deps.getMetaMap());
        showToast(`素材已入池：${info.title}`, 'ok');
        await deps.onReload(slug);
      }
      return true;
    } catch (err) {
      if (!isAbortError(err) && !silent) {
        showToast(`加入素材失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
      return false;
    }
  };

  const removeSourcePath = async (path: string): Promise<void> => {
    const slug = deps.getSlug();
    if (!slug) return;
    const info = resolveSourceLabel(path, deps.getMetaMap());
    try {
      await deps.api.removeSource(slug, path);
      showToast(`已移出：${info.title}`, 'ok');
      await deps.onReload(slug);
    } catch (err) {
      if (isAbortError(err)) return;
      showToast(`移除失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  // 事件绑定
  addPathBtn.addEventListener('click', () => {
    const p = addPathInput.value.trim();
    if (!p) {
      showToast('请输入素材路径', 'err');
      return;
    }
    void addSourcePath(p);
  });

  stabsEl.addEventListener('click', (ev) => {
    const tabBtn = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-pool-tab]');
    if (!tabBtn) return;
    const next = (tabBtn.getAttribute('data-pool-tab') || 'mine') as SupplyTab;
    if (next !== supplyTab) {
      supplyTab = next;
      poolEl.innerHTML = '';
      renderSupply();
      if (supplyTab === 'mine' && !myMatLoaded) void loadMyMaterials();
    }
  });

  sourcesEl.addEventListener('click', (ev) => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    const rmBtn = t.closest<HTMLElement>('[data-cm2-rmsrc]');
    if (rmBtn) {
      const p = rmBtn.getAttribute('data-cm2-rmsrc') || '';
      if (p) void removeSourcePath(p);
      return;
    }
    const tog = t.closest<HTMLElement>('[data-cm2-sectog]');
    if (tog) {
      const p = tog.getAttribute('data-cm2-sectog') || '';
      if (openSectionCards.has(p)) openSectionCards.delete(p);
      else openSectionCards.add(p);
      renderSourcesAndBudget();
    }
  });

  sourcesEl.addEventListener('change', (ev) => {
    const box = ev.target as HTMLInputElement | null;
    const p = box?.getAttribute('data-cm2-sec');
    if (!p || box?.type !== 'checkbox') return;
    const checked = Array.from(sourcesEl.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'))
      .filter((el) => el.checked && el.getAttribute('data-cm2-sec') === p)
      .map((el) => el.value);
    void addSourcePath(p, checked);
  });

  poolEl.addEventListener('click', async (ev) => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    if (t.closest('[data-mine-retry]')) {
      void loadMyMaterials();
      return;
    }
    if (t.closest('[data-disc-more]')) {
      showAllDiscover = !showAllDiscover;
      renderSupply();
      return;
    }
    if (t.closest('[data-cm2-tray-all]')) {
      const slug = deps.getSlug();
      if (!slug) return;
      const added = addedSet();
      const targets = stagingTray
        .list()
        .map(trayMaterialId)
        .filter((id) => id && !added.has(`material://${id}`));
      let ok = 0;
      for (const id of targets) {
        if (deps.isDisposed() || deps.getSlug() !== slug) break;
        if (await addMaterialById(id, true)) ok += 1;
      }
      if (!deps.isDisposed() && deps.getSlug() === slug) {
        await deps.onReload(slug);
        showToast(`已从创作篮导入 ${ok} 篇素材`, 'ok');
      }
      return;
    }
    const mtAdd = t.closest<HTMLElement>('[data-cm2-mtadd]');
    if (mtAdd) {
      const id = mtAdd.getAttribute('data-cm2-mtadd') || '';
      if (id) void addMaterialById(id);
      return;
    }
    const mtRm = t.closest<HTMLElement>('[data-cm2-mtrm]');
    if (mtRm) {
      const id = mtRm.getAttribute('data-cm2-mtrm') || '';
      if (id) void removeSourcePath(`material://${id}`);
      return;
    }
    const addBtn = t.closest<HTMLElement>('[data-cm2-add]');
    if (addBtn) {
      const p = addBtn.getAttribute('data-cm2-add') || '';
      if (p) void addSourcePath(p);
      return;
    }
    const rmBtn = t.closest<HTMLElement>('[data-cm2-rm]');
    if (rmBtn) {
      const p = rmBtn.getAttribute('data-cm2-rm') || '';
      if (p) void removeSourcePath(p);
    }
  });

  poolEl.addEventListener('input', (ev) => {
    const inp = ev.target as HTMLInputElement | null;
    if (!inp?.hasAttribute('data-mine-q')) return;
    myMatQuery = inp.value.trim();
    if (myMatTimer) clearTimeout(myMatTimer);
    myMatTimer = setTimeout(() => {
      void loadMyMaterials();
    }, 220);
  });

  personaSelect.addEventListener('change', async () => {
    const slug = deps.getSlug();
    if (!slug) return;
    const nextPersona = personaSelect.value;
    personaSelect.disabled = true;
    try {
      const res = await deps.api.novelSummaryAction(slug, {
        action: 'persona',
        voice_persona: nextPersona,
      });
      const detail = deps.getDetail();
      if (detail && detail.slug === slug) {
        detail.voice_persona = String(res.voice_persona ?? nextPersona);
      }
      showToast(nextPersona ? `文风人设已切换：${nextPersona}` : '文风人设已回档案缺省', 'ok');
    } catch (err) {
      if (!isAbortError(err)) {
        showToast(`人设切换失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
    } finally {
      personaSelect.disabled = !deps.getSlug();
    }
  });

  const unsubTray = stagingTray.subscribe(() => {
    seedMetaFromLists();
    if (!deps.isDisposed()) renderSupply();
  });

  // 默认预热我的素材以补全已入池 material:// 标题字典
  void loadMyMaterials();

  return {
    render(): void {
      seedMetaFromLists();
      renderSupply();
      renderSourcesAndBudget();
    },
    seedMetaFromLists,
    destroy(): void {
      if (myMatTimer) clearTimeout(myMatTimer);
      myMatTimer = null;
      unsubTray();
    },
  };
}
