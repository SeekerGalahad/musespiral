/**
 * Studio 2.0 Phase 1 · 流水线「官方推荐场景配方」卡片墙（Lane 3 / S4，正典 §4.2-1）。
 *
 * 裸 `#plugin-run`（`#pr-pick` 清单态）顶部渲染 4 张官方配方卡：一键「打开预检」
 * （进 `#plugin-pipeline?id=<recipe>` 画布）或「克隆微调」（走现役
 * `POST /api/pipelines` 存出一条可改的副本，再进画布；零新增 POST）。
 * 右上角挂「插件与依赖管理」与「自定义编排（高级）」两个经典入口。
 *
 * 注入面：宿主 `<div id="ms-plx-recipes">` 是 `#pr-pick` 的**兄弟节点**——
 * 经典 `prPaint()` 每次重写 `#pr-pick.innerHTML` 都碰不到它。可见性跟随
 * `#pr-pick[hidden]`（观察器镜像，经典壳 0 字节改动），仅在可见时拉取。
 *
 * 接线归属 Integrator 收口单元：本文件只被 `pipeline_bridge.ts` 动态
 * `import('./pipeline_recipes_view')`（懒 chunk，`app.js` +0 B）。
 */
import { getJSON, postJSON } from '../core/api';
import { showToast } from '../core/dom';
import { buildWorkflowHash } from '../core/workflow_context';
import './pipeline_ux.css';

export interface RecipeNode {
  id: string;
  plugin: string;
}

export interface RecipeView {
  id: string;
  name: string;
  category?: string;
  summary?: string;
  accepts_label?: string;
  accepts_material_types?: string[];
  accepts_extensions?: string[];
  uses_ai: boolean;
  ai_nodes_count: number;
  batch_mode?: string;
  ready?: boolean;
  missing_plugins?: string[];
  nodes?: RecipeNode[];
}

export interface RecipesPayload {
  ok?: boolean;
  recipes?: RecipeView[];
}

/** 最小元素面（真实 DOM 的 HTMLElement 与 node 测试垫片都结构化满足）。 */
export interface PlxEl {
  className: string;
  textContent: string;
  hidden: boolean;
  disabled: boolean;
  readonly firstChild: PlxEl | null;
  readonly firstElementChild: PlxEl | null;
  readonly parentElement: PlxEl | null;
  classList: { add(cls: string): void; remove(cls: string): void; toggle(cls: string, on?: boolean): void; contains(cls: string): boolean };
  setAttribute(key: string, value: string): void;
  getAttribute(key: string): string | null;
  appendChild(node: PlxEl): PlxEl;
  insertBefore(node: PlxEl, ref: PlxEl | null): PlxEl;
  removeChild(node: PlxEl): PlxEl;
  remove(): void;
  addEventListener(ev: string, fn: (e?: unknown) => void): void;
  querySelectorAll(sel: string): PlxEl[];
  querySelector(sel: string): PlxEl | null;
}

/** 最小 document 面（node 测试垫片可替身；真实调用用全局 document）。 */
export interface RecipesDoc {
  createElement(tag: string): PlxEl;
  getElementById(id: string): PlxEl | null;
}

export type JsonGet = (path: string) => Promise<unknown>;
export type JsonPost = (path: string, body: unknown) => Promise<unknown>;

export interface RecipesDeps {
  get?: JsonGet;
  post?: JsonPost;
  doc?: RecipesDoc;
  toast?: (msg: string, kind?: 'info' | 'ok' | 'err') => void;
  navigate?: (hash: string) => void;
  cloneSuffix?: () => string;
}

export const RECIPES_HOST_ID = 'ms-plx-recipes';

/** 算力徽章文案（正典 §4.2-1「本地免费 / AI 推理」口径）。 */
export function recipeCostLabel(recipe: RecipeView): string {
  const n = Number(recipe.ai_nodes_count) || 0;
  return recipe.uses_ai ? `AI 推理 · ${n} 个 AI 节点` : '本地免费 · 0 次大模型调用';
}

export function recipeAcceptsLabel(recipe: RecipeView): string {
  const label = String(recipe.accepts_label ?? '').trim();
  if (label) return label;
  return (recipe.accepts_material_types ?? []).join(' / ') || '未声明输入类型';
}

/** 打开画布（预检在该页消费 `GET /api/pipelines/preflight`）。 */
export function recipeOpenHash(recipeId: string): string {
  return buildWorkflowHash('plugin-run', { id: recipeId });
}

/** 克隆微调：官方配方 → 一条独立命名的已存流水线（不覆盖同名用户副本）。 */
export function clonePipelineBody(
  recipe: RecipeView,
  suffix: string,
): { id: string; name: string; nodes: RecipeNode[]; confirm: true } {
  const base = String(recipe.id || 'pl').replace(/[^A-Za-z0-9_-]+/g, '-');
  return {
    id: `${base}-${suffix}`,
    name: `${recipe.name || base}（微调副本）`,
    nodes: (recipe.nodes ?? []).map((n) => ({ id: String(n.id), plugin: String(n.plugin) })),
    confirm: true,
  };
}

function mk(doc: RecipesDoc, tag: string, cls = '', text = ''): PlxEl {
  const node = doc.createElement(tag);
  if (cls) node.className = cls;
  if (text) node.textContent = text;
  return node;
}

/** 单张配方卡（全部动态文本走 textContent；按钮带 data 属性供事件绑定）。 */
export function renderRecipeCard(doc: RecipesDoc, recipe: RecipeView): PlxEl {
  const card = mk(doc, 'article', `ms-plx-recipe-card${recipe.ready === false ? ' is-off' : ''}`);
  card.setAttribute('data-recipe', String(recipe.id));
  card.appendChild(mk(doc, 'h3', 'ms-plx-recipe-name', String(recipe.name || recipe.id)));
  if (recipe.summary) card.appendChild(mk(doc, 'p', 'ms-plx-recipe-sum', String(recipe.summary)));

  const meta = mk(doc, 'div', 'ms-plx-recipe-meta');
  meta.appendChild(
    mk(doc, 'span', `ms-plx-chip ${recipe.uses_ai ? 'is-ai' : 'is-local'}`, recipeCostLabel(recipe)),
  );
  const acceptsText = recipeAcceptsLabel(recipe);
  const acceptsChip = mk(doc, 'span', 'ms-plx-chip is-quiet', acceptsText);
  acceptsChip.setAttribute('title', acceptsText);
  meta.appendChild(acceptsChip);
  if (recipe.batch_mode === 'single_first') {
    meta.appendChild(mk(doc, 'span', 'ms-plx-chip is-quiet', '单文件处理'));
  }
  card.appendChild(meta);

  const missing = recipe.missing_plugins ?? [];
  if (missing.length) {
    card.appendChild(
      mk(doc, 'p', 'ms-plx-recipe-miss', `缺少插件：${missing.join('、')}（先去插件清单安装）`),
    );
  }

  const acts = mk(doc, 'div', 'ms-plx-recipe-acts');
  const open = mk(doc, 'button', 'btn btn-primary', '打开预检');
  open.setAttribute('type', 'button');
  open.setAttribute('data-recipe-open', String(recipe.id));
  acts.appendChild(open);
  const clone = mk(doc, 'button', 'btn', '克隆微调');
  clone.setAttribute('type', 'button');
  clone.setAttribute('data-recipe-clone', String(recipe.id));
  acts.appendChild(clone);
  card.appendChild(acts);
  return card;
}

function renderWall(doc: RecipesDoc, host: PlxEl, recipes: RecipeView[]): void {
  while (host.firstChild) host.removeChild(host.firstChild);

  const head = mk(doc, 'div', 'ms-plx-recipes-head');
  const titleBox = mk(doc, 'div', '');
  titleBox.appendChild(mk(doc, 'h2', 'ms-plx-recipes-title', '官方推荐场景配方'));
  titleBox.appendChild(
    mk(
      doc,
      'p',
      'ms-plx-recipes-sub',
      '选一个场景直接跑；「克隆微调」会存出一条可改的副本，原配方不受影响',
    ),
  );
  head.appendChild(titleBox);

  const links = mk(doc, 'div', 'ms-plx-recipes-links');
  const plugins = mk(doc, 'a', 'btn', '🧩 插件与依赖管理');
  plugins.setAttribute('href', '#plugins');
  links.appendChild(plugins);
  const custom = mk(doc, 'a', 'btn btn-ghost', '自定义编排（高级）');
  custom.setAttribute('href', '#plugins?new=1');
  links.appendChild(custom);
  head.appendChild(links);
  host.appendChild(head);

  const grid = mk(doc, 'div', 'ms-plx-recipe-grid');
  for (const recipe of recipes) grid.appendChild(renderRecipeCard(doc, recipe));
  host.appendChild(grid);
}

export interface RecipesHandle {
  destroy(): void;
}

/** 挂载配方墙（幂等；`#pr-pick` 不存在时返回 null——非本视图零副作用）。 */
export function mountPipelineRecipes(deps: RecipesDeps = {}): RecipesHandle | null {
  const doc = deps.doc ?? (document as unknown as RecipesDoc);
  const get: JsonGet = deps.get ?? ((path) => getJSON(path));
  const post: JsonPost = deps.post ?? ((path, body) => postJSON(path, body));
  const toast = deps.toast ?? showToast;
  const navigate =
    deps.navigate ??
    ((hash: string) => {
      if (typeof window !== 'undefined') window.location.hash = hash;
    });
  const cloneSuffix = deps.cloneSuffix ?? (() => Date.now().toString(36).slice(-4));

  const pick = doc.getElementById('pr-pick');
  const parent = pick?.parentElement;
  if (!pick || !parent) return null;

  const host = doc.getElementById(RECIPES_HOST_ID) ?? mk(doc, 'div', 'ms-plx-recipes');
  if (!doc.getElementById(RECIPES_HOST_ID)) {
    host.setAttribute('id', RECIPES_HOST_ID);
    parent.insertBefore(host, pick);
  }

  let recipes: RecipeView[] | null = null;
  let requested = false;
  let disposed = false;

  const bindClicks = (): void => {
    for (const btn of host.querySelectorAll('[data-recipe-open]')) {
      btn.addEventListener('click', () => {
        const id = btn.getAttribute('data-recipe-open') ?? '';
        if (id) navigate(recipeOpenHash(id));
      });
    }
    for (const btn of host.querySelectorAll('[data-recipe-clone]')) {
      btn.addEventListener('click', () => {
        const id = btn.getAttribute('data-recipe-clone') ?? '';
        const recipe = (recipes ?? []).find((r) => String(r.id) === id);
        if (!recipe) return;
        const body = clonePipelineBody(recipe, cloneSuffix());
        btn.disabled = true;
        void post('/api/pipelines', body)
          .then(() => {
            toast(`已克隆为「${body.name}」，进入画布继续微调`, 'ok');
            navigate(recipeOpenHash(body.id));
          })
          .catch((err: unknown) => {
            toast(`克隆失败：${err instanceof Error ? err.message : String(err)}`, 'err');
            btn.disabled = false;
          });
      });
    }
  };

  const load = (): void => {
    if (requested || recipes) return;
    requested = true;
    host.textContent = '正在加载官方配方…';
    void get('/api/pipelines/recipes')
      .then((raw) => {
        if (disposed) return;
        const list = ((raw ?? {}) as RecipesPayload).recipes ?? [];
        if (!list.length) {
          host.remove();
          return;
        }
        recipes = list;
        renderWall(doc, host, list);
        bindClicks();
      })
      .catch(() => {
        // 配方路由尚未接线（S5 之前）或后端不可用：静默退回经典清单页
        if (!disposed) host.remove();
      });
  };

  const syncVisibility = (): void => {
    host.hidden = pick.hidden;
    if (!pick.hidden) load();
  };

  syncVisibility();
  const Observer = (globalThis as { MutationObserver?: typeof MutationObserver }).MutationObserver;
  let observer: MutationObserver | null = null;
  if (Observer) {
    observer = new Observer(syncVisibility);
    observer.observe(pick as unknown as Node, { attributes: true, attributeFilter: ['hidden'] });
  }

  return {
    destroy(): void {
      disposed = true;
      observer?.disconnect();
      host.remove();
    },
  };
}
