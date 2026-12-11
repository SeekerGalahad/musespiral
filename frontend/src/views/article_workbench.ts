/**
 * B1-2 `#article` 3 栏专注工作台与懒加载 CM6 协调器（Doc 02 §1.3 / §4 Q1–Q5）。
 *
 * 严格约束：
 * - 仅使用 `import type` 引用 editor 模块类型；真实代码通过动态 `import('../editor/cm6_shell')`
 *   按需加载，保证 `@codemirror/*` 绝不进入首屏 `dist/app.js`。
 * - 集成 `draft_guard`（Q4）、`store` 世代号守卫（Q2）、`sse` 编审事件实时挂载、
 *   以及 Per-Hunk 乐观锁应用（`POST /api/article/apply`）。
 */

import { ApiError, postJSON } from '../core/api';
import {
  draftGuard,
  makeArticleDraftKey,
  sha256Hex,
  type DraftGuard,
} from '../core/draft_guard';
import { showToast } from '../core/dom';
import { on as sseOn } from '../core/sse';
import { ReactiveStore, studioStore } from '../core/store';

import type { EditorialAnnotation } from '../editor/annotations';
import type { Cm6ShellHandle } from '../editor/cm6_shell';
import type { DiffHunk } from '../editor/hunk_diff';
import type { OutlineHeading } from '../editor/outline';
import type { SlashCommandSpec } from '../editor/slash_menu';

type Cm6Module = typeof import('../editor/cm6_shell');
type OutlineModule = typeof import('../editor/outline');
type AnnotationsModule = typeof import('../editor/annotations');

let cachedCm6Mod: Promise<Cm6Module> | null = null;
let cachedOutlineMod: Promise<OutlineModule> | null = null;
let cachedAnnotMod: Promise<AnnotationsModule> | null = null;

export function loadCm6Module(): Promise<Cm6Module> {
  if (!cachedCm6Mod) {
    cachedCm6Mod = import('../editor/cm6_shell');
  }
  return cachedCm6Mod;
}

function loadOutlineModule(): Promise<OutlineModule> {
  if (!cachedOutlineMod) {
    cachedOutlineMod = import('../editor/outline');
  }
  return cachedOutlineMod;
}

function loadAnnotationsModule(): Promise<AnnotationsModule> {
  if (!cachedAnnotMod) {
    cachedAnnotMod = import('../editor/annotations');
  }
  return cachedAnnotMod;
}

export interface ArticleWorkbenchOptions {
  store?: ReactiveStore;
  guard?: DraftGuard;
  rootName?: string;
  onSaveArticle?: (path: string, content: string) => Promise<void>;
  onSlashAi?: (path: string, selectionText: string) => void;
  /** 正文经 `POST /api/article/apply` 落盘后回灌：classic 视图同步 CM5 / textarea（BUG-B2-1③）。 */
  onBodySynced?: (body: string, bodySha256: string) => void;
}

export class ArticleWorkbench {
  private readonly store: ReactiveStore;
  private readonly guard: DraftGuard;
  private readonly rootName: string;
  private readonly onSaveArticle?: (path: string, content: string) => Promise<void>;
  private readonly onSlashAi?: (path: string, selectionText: string) => void;
  /** 灌正文（BUG-B2-1③）：回调供 classic 视图同步 CM5/textarea；字段供无 shell 时读取。 */
  onBodySynced?: (body: string, bodySha256: string) => void;
  lastSyncedBody = '';

  private shell: Cm6ShellHandle | null = null;
  private container: HTMLElement | null = null;
  private outlineEl: HTMLElement | null = null;
  private charCountEl: HTMLElement | null = null;
  private savedEl: HTMLElement | null = null;
  private dirty = false;
  private activePath = '';
  private activeBaseSha = '';
  private activeBaseLength = 0;

  private unregisterDirty: (() => void) | null = null;
  private unsubSse: Array<() => void> = [];

  constructor(opts: ArticleWorkbenchOptions = {}) {
    this.store = opts.store ?? studioStore;
    this.guard = opts.guard ?? draftGuard;
    this.rootName = opts.rootName ?? 'default';
    this.onSaveArticle = opts.onSaveArticle;
    this.onSlashAi = opts.onSlashAi;
    this.onBodySynced = opts.onBodySynced;
  }
  isMounted(): boolean {
    return this.shell !== null;
  }

  isDirty(): boolean {
    return this.dirty;
  }

  getShell(): Cm6ShellHandle | null {
    return this.shell;
  }

  /**
   * 懒加载 CM6 并挂载到 `#article` 中栏容器；幂等可重入。
   */
  async mount(
    host: HTMLElement,
    initialDoc = '',
    domRefs: {
      outlineEl?: HTMLElement | null;
      charCountEl?: HTMLElement | null;
      savedEl?: HTMLElement | null;
    } = {},
  ): Promise<Cm6ShellHandle> {
    this.container = host;
    this.outlineEl = domRefs.outlineEl ?? null;
    this.charCountEl = domRefs.charCountEl ?? null;
    this.savedEl = domRefs.savedEl ?? null;

    if (this.shell) {
      return this.shell;
    }

    const cm6 = await loadCm6Module();
    this.shell = cm6.mountCm6Shell({
      parent: host,
      doc: initialDoc,
      onUserChange: (docText) => {
        this.dirty = true;
        this.updateStatusUi(docText);
        this.scheduleDraftPersist(docText);
        this.guard.refreshIndicator();
        void this.refreshOutline(docText);
      },
      onSave: (docText) => {
        void this.saveCurrent(docText);
      },
      onSlashAction: (cmd: SlashCommandSpec, view) => {
        if (cmd.id === 'ai' && this.onSlashAi) {
          const sel = view.state.selection.main;
          const selected = view.state.sliceDoc(sel.from, sel.to);
          this.onSlashAi(this.activePath, selected);
          return true;
        }
        return false;
      },
    });

    this.unregisterDirty = this.guard.register('article:cm6', {
      category: 'editor',
      label: this.activePath ? `文章正文 (${this.activePath})` : '文章正文',
      isDirty: () => this.dirty,
      flush: () => this.flushDraftNow(),
    });

    this.bindSseEvents();
    this.updateStatusUi(initialDoc);
    void this.refreshOutline(initialDoc);
    return this.shell;
  }

  /**
   * 切换文章：推进 articleGen（Q2）、物理重建 CM6 EditorState 隔离撤销栈（Q3），
   * 并检查是否存在本地未提交草稿。
   */
  async openArticle(
    relPath: string,
    serverContent: string,
    baseSha = '',
  ): Promise<{ articleGen: number; recoveredDraft: boolean }> {
    const prevPath = this.activePath;
    if (prevPath && prevPath !== relPath && this.dirty) {
      this.flushDraftNow();
    }

    const gen = this.store.bumpArticleGen(relPath, baseSha);
    this.activePath = relPath;
    this.activeBaseSha = baseSha || (await sha256Hex(serverContent));
    this.activeBaseLength = serverContent.length;
    this.dirty = false;

    if (this.shell) {
      this.shell.resetDocument(serverContent);
    }
    this.updateStatusUi(serverContent);
    void this.refreshOutline(serverContent);

    const draftKey = makeArticleDraftKey(this.rootName, relPath);
    const localDraft = await this.guard.get(draftKey);
    // Q2 回调守卫：若异步拉取期间用户已切走文章，放弃 UI 写入
    if (gen !== this.store.getState().articleGen) {
      return { articleGen: gen, recoveredDraft: false };
    }

    const hasNewerDraft = Boolean(
      localDraft && localDraft.content !== serverContent,
    );
    return { articleGen: gen, recoveredDraft: hasNewerDraft };
  }

  /**
   * 外部重载正文（不污染撤销栈、不标脏，满足 Q3 / Q5）。
   */
  syncExternalContent(content: string, expectedGen?: number): boolean {
    if (expectedGen !== undefined && expectedGen !== this.store.getState().articleGen) {
      return false;
    }
    if (!this.shell) return false;
    this.shell.setValueExternal(content);
    this.updateStatusUi(content);
    void this.refreshOutline(content);
    return true;
  }

  insertCitation(srcId: string): boolean {
    if (!this.shell || !srcId) return false;
    this.shell.insertAtCursor(`[@${srcId}]`);
    return true;
  }

  setAnnotations(annotations: readonly EditorialAnnotation[]): void {
    this.shell?.setAnnotations(annotations);
  }

  setHunks(hunks: readonly DiffHunk[]): void {
    this.shell?.setHunks(hunks);
  }

  /** 一键采纳单条编审批注 → POST /api/article/apply（Wave B-2 BUG-B2-1：confirm:true +
   *  body/body_sha256 推进乐观锁并回灌正文；409 如实提示并返回 false）。 */
  async applyAnnotationSuggestion(ann: EditorialAnnotation): Promise<boolean> {
    if (!this.activePath || !ann.suggested_replacement) return false;
    const patch = (await loadAnnotationsModule()).annotationToHunkPatch(ann);
    if (!patch) return false;

    const capturedPath = this.activePath;
    const capturedGen = this.store.getState().articleGen;
    let res: { body?: string; body_sha256?: string; sha256?: string };
    try {
      res = await postJSON<typeof res>(
        '/api/article/apply',
        {
          confirm: true, article: capturedPath, source: 'editorial',
          scope: 'hunks', base_sha256: this.activeBaseSha, hunks: [patch],
        },
        { abortKey: `article:apply:${capturedPath}` },
      );
    } catch (err) {
      // 乐观锁冲突：如实告知并让对方重算，绝不静默覆写。
      if (!(err instanceof ApiError) || err.status !== 409) throw err;
      showToast('正文已变更，请刷新编审或基于最新正文重算', 'info');
      return false;
    }
    if (capturedGen === this.store.getState().articleGen && typeof res.body === 'string') {
      this.activeBaseSha = String(res.body_sha256 ?? res.sha256 ?? this.activeBaseSha);
      this.lastSyncedBody = res.body;
      this.shell?.setValueExternal(res.body);
      this.dirty = false;
      this.updateStatusUi(res.body);
      await this.guard.remove(makeArticleDraftKey(this.rootName, capturedPath));
      this.onBodySynced?.(res.body, this.activeBaseSha); // classic 视图同步 CM5/textarea
    }
    return true;
  }

  togglePane(side: 'left' | 'right', force?: boolean): boolean {
    const state = this.store.getState();
    const next = force ?? (side === 'left' ? !state.leftOpen : !state.rightOpen);
    if (side === 'left') {
      this.store.setState({ leftOpen: next });
    } else {
      this.store.setState({ rightOpen: next });
    }
    return next;
  }

  setRightTab(tab: string): void {
    this.store.setState({ rightTab: tab });
  }

  async saveCurrent(docText?: string): Promise<void> {
    const content = docText ?? this.shell?.getValue() ?? '';
    const capturedPath = this.activePath;
    const capturedGen = this.store.getState().articleGen;
    if (!capturedPath) return;

    if (this.onSaveArticle) {
      await this.onSaveArticle(capturedPath, content);
    }
    await this.guard.remove(makeArticleDraftKey(this.rootName, capturedPath));
    if (capturedGen === this.store.getState().articleGen) {
      this.dirty = false;
      this.activeBaseSha = await sha256Hex(content);
      this.activeBaseLength = content.length;
      this.updateStatusUi(content);
      this.guard.refreshIndicator();
      showToast('正文已保存', 'ok');
    }
  }

  flushDraftNow(): void {
    if (!this.dirty || !this.activePath || !this.shell) return;
    const key = makeArticleDraftKey(this.rootName, this.activePath);
    const content = this.shell.getValue();
    this.guard.flushDraft(
      key,
      {
        key,
        kind: 'article',
        root: this.rootName,
        path: this.activePath,
        content,
        cursor: this.shell.getCursor(),
        baseHash: this.activeBaseSha,
        baseLength: this.activeBaseLength,
        updatedAt: Date.now(),
      },
      true,
    );
  }

  private scheduleDraftPersist(content: string): void {
    if (!this.activePath) return;
    const capturedPath = this.activePath;
    const key = makeArticleDraftKey(this.rootName, capturedPath);
    this.guard.scheduleSave(key, () => ({
      key,
      kind: 'article',
      root: this.rootName,
      path: capturedPath,
      content: this.shell ? this.shell.getValue() : content,
      cursor: this.shell ? this.shell.getCursor() : null,
      baseHash: this.activeBaseSha,
      baseLength: this.activeBaseLength,
      updatedAt: Date.now(),
    }));
  }

  private updateStatusUi(text: string): void {
    if (this.charCountEl) {
      this.charCountEl.textContent = String(text.length);
    }
    if (this.savedEl) {
      this.savedEl.textContent = this.dirty ? '未保存' : '已保存';
    }
  }

  private async refreshOutline(text: string): Promise<OutlineHeading[]> {
    const mod = await loadOutlineModule();
    const headings = mod.extractOutline(text, { minLevel: 2, maxLevel: 3 });
    if (this.outlineEl && this.shell) {
      const shellRef = this.shell;
      mod.renderOutlineList(this.outlineEl, headings, (h) => {
        shellRef.jumpToLine(h.line);
      });
    }
    return headings;
  }

  private bindSseEvents(): void {
    if (this.unsubSse.length > 0) return;
    const onEditorial = (data: Record<string, unknown>) => {
      const article = String(data.article ?? '');
      if (!article || article !== this.activePath) return;
      const anns = data.annotations;
      if (Array.isArray(anns)) {
        this.setAnnotations(anns as EditorialAnnotation[]);
      }
    };
    this.unsubSse.push(sseOn('editorial.reviewer_done', onEditorial));
    this.unsubSse.push(sseOn('editorial.done', onEditorial));
  }

  destroy(): void {
    this.flushDraftNow();
    if (this.unregisterDirty) {
      this.unregisterDirty();
      this.unregisterDirty = null;
    }
    for (const unsub of this.unsubSse) {
      unsub();
    }
    this.unsubSse = [];
    if (this.shell) {
      this.shell.destroy();
      this.shell = null;
    }
    this.container = null;
  }
}

export const articleWorkbench = new ArticleWorkbench();
export default articleWorkbench;
