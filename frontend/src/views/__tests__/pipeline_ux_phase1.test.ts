/**
 * Studio 2.0 Phase 1 · S4「流水线配方墙 + 透明预检 + 人话画布」Vitest 锁（正典 §6.1 S4）。
 *
 * 锁死验收四条：
 *  ① 裸 `#plugin-run` 首屏见 4 张官方配方卡（清单态配方墙，`#pr-pick` 为兄弟注入）；
 *  ② `#plugin-pipeline?id=` 展示透明预检卡与人话节点卡（工程详情默认折叠）；
 *  ③ 0 兼容时禁用运行按钮并给推荐配方一键切换；
 *  ④ `#material` 送入弹窗前置过滤（官方配方按素材类型前置高亮，不兼容灰显说明原因）。
 *
 * 另锁双轨纪律：两块新 UI 都是**动态 import**（`pipeline_bridge` 源码零静态 import
 * 它们）、`#pr-pick` / `#pr-flow` 自身 DOM 不被新代码接管，以及过期响应丢弃
 * （ticket 守卫，正典 §三 Q2）。
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { pickRecipesForTypes, pipelineEntryHash, recipeBatchLabel } from '../material_pipeline_picker';
import {
  clonePipelineBody,
  mountPipelineRecipes,
  recipeAcceptsLabel,
  recipeCostLabel,
  recipeOpenHash,
} from '../pipeline_recipes_view';
import {
  computeLabel,
  DETAIL_STORAGE_KEY,
  inputCheckLabel,
  pipelineIdFromHash,
  preflightPath,
  readDetailOpen,
  routingTargetsLabel,
  runButtonState,
  storeDetailOpen,
} from '../pipeline_preflight_types';
import { mountPipelinePreflight } from '../pipeline_preflight';
import { nodeCostLabel, nodeStatusText, renderNodeCard } from '../pipeline_node_cards';
import type { PreflightPayload } from '../pipeline_preflight_types';
import type { RecipeView } from '../pipeline_recipes_view';

// ── 假 DOM：覆盖两块新 UI 消费到的面（createElement / getElementById /
//    append / insertBefore / removeChild / firstChild / querySelector(All) /
//    className / textContent / hidden / parentElement / 事件直听） ──────────

class FakeEl {
  tagName: string;
  className = '';
  textContent = '';
  hidden = false;
  disabled = false;
  attrs: Record<string, string> = {};
  children: FakeEl[] = [];
  parentElement: FakeEl | null = null;
  listeners: Record<string, Array<(ev?: unknown) => void>> = {};

  constructor(tag: string) {
    this.tagName = tag.toUpperCase();
  }

  get firstChild(): FakeEl | null {
    return this.children[0] ?? null;
  }

  get firstElementChild(): FakeEl | null {
    return this.children[0] ?? null;
  }

  get classList(): { add(cls: string): void; remove(cls: string): void; toggle(cls: string, on?: boolean): void; contains(cls: string): boolean } {
    return {
      add: (cls: string) => {
        if (!this.className.split(/\s+/).includes(cls)) this.className = `${this.className} ${cls}`.trim();
      },
      remove: (cls: string) => {
        this.className = this.className.split(/\s+/).filter((c) => c && c !== cls).join(' ');
      },
      toggle: (cls: string, on?: boolean) => {
        const has = this.className.split(/\s+/).includes(cls);
        const want = on === undefined ? !has : on;
        if (want && !has) this.className = `${this.className} ${cls}`.trim();
        if (!want && has) this.className = this.className.split(/\s+/).filter((c) => c && c !== cls).join(' ');
      },
      contains: (cls: string) => this.className.split(/\s+/).includes(cls),
    };
  }

  setAttribute(key: string, value: string): void {
    this.attrs[key] = String(value);
    if (key === 'class') this.className = String(value);
    if (key === 'id') registry.set(String(value), this);
  }

  getAttribute(key: string): string | null {
    return this.attrs[key] ?? null;
  }

  addEventListener(ev: string, fn: (ev?: unknown) => void): void {
    (this.listeners[ev] ??= []).push(fn);
  }

  click(): void {
    for (const fn of [...(this.listeners.click ?? [])]) fn({ target: this });
  }

  appendChild(node: FakeEl): FakeEl {
    detach(node);
    this.children.push(node);
    node.parentElement = this;
    return node;
  }

  insertBefore(node: FakeEl, ref: FakeEl | null): FakeEl {
    detach(node);
    const i = ref ? this.children.indexOf(ref) : -1;
    this.children.splice(i < 0 ? this.children.length : i, 0, node);
    node.parentElement = this;
    return node;
  }

  removeChild(node: FakeEl): FakeEl {
    detach(node);
    return node;
  }

  remove(): void {
    detach(this);
    for (const [k, v] of registry) if (v === this) registry.delete(k);
  }

  all(): FakeEl[] {
    return [this, ...this.children.flatMap((c) => c.all())];
  }

  querySelectorAll(sel: string): FakeEl[] {
    const valued = sel.match(/^\[([\w-]+)="([^"]*)"\]$/);
    const present = sel.match(/^\[([\w-]+)\]$/);
    return this.all().filter((n) => {
      if (n === this) return false;
      if (valued) return n.attrs[valued[1]!] === valued[2];
      if (present) return present[1]! in n.attrs;
      if (sel.startsWith('.')) return n.className.split(/\s+/).includes(sel.slice(1));
      return n.tagName === sel.toUpperCase();
    });
  }

  querySelector(sel: string): FakeEl | null {
    return this.querySelectorAll(sel)[0] ?? null;
  }

  text(): string {
    return this.all().map((n) => n.textContent).join(' ');
  }
}

const registry = new Map<string, FakeEl>();

function detach(node: FakeEl): void {
  const parent = node.parentElement;
  if (!parent) return;
  const i = parent.children.indexOf(node);
  if (i >= 0) parent.children.splice(i, 1);
  node.parentElement = null;
}

function installDoc(): { createElement(tag: string): FakeEl; getElementById(id: string): FakeEl | null } {
  registry.clear();
  const doc = {
    createElement: (tag: string) => new FakeEl(tag),
    getElementById: (id: string) => registry.get(id) ?? null,
  };
  vi.stubGlobal('document', doc);
  return doc;
}

function host(id: string, cls = ''): FakeEl {
  const node = new FakeEl('div');
  node.className = cls;
  node.setAttribute('id', id);
  return node;
}

const flush = (): Promise<void> => new Promise((r) => setTimeout(r, 0));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

// ── 夹具：4 条官方配方（与后端 recipes_service.list_recipes 同形） ────────

const RECIPES: RecipeView[] = [
  {
    id: 'recipe-video-to-article', name: '视频/播客 → 带时间戳图文稿', category: 'av',
    summary: '把本地或素材库音视频自动转写、提炼高光切片并起草成文（需人工采纳）',
    accepts_label: '视频 / 音频文件（MP4, MOV, MP3, WAV, M4A 等）',
    accepts_material_types: ['video', 'audio'],
    accepts_extensions: ['.mp4', '.mov', '.mp3'], uses_ai: true, ai_nodes_count: 2,
    batch_mode: 'single_first', ready: true, missing_plugins: [],
    nodes: [{ id: 'src', plugin: 'local-file' }, { id: 'asr', plugin: 'transcribe' },
      { id: 'ks', plugin: 'key-segment' }, { id: 'aw', plugin: 'article-writer' },
      { id: 'sink', plugin: 'material-sink' }],
  },
  {
    id: 'recipe-subtitle-to-article', name: '字幕文件 → 重点切片与成稿', category: 'text',
    summary: '解析人工字幕跳过语音识别，提炼重点切片并起草成文（需人工采纳）',
    accepts_label: '字幕文件（.srt / .vtt）', accepts_material_types: ['text'],
    accepts_extensions: ['.srt', '.vtt'], uses_ai: true, ai_nodes_count: 2,
    batch_mode: 'single_first', ready: true, missing_plugins: [],
    nodes: [{ id: 'sub', plugin: 'subtitle' }],
  },
  {
    id: 'recipe-doc-extract', name: '文档（PDF/Word/EPUB）→ 提取文本', category: 'text',
    summary: '把文档提取成纯文本/Markdown，纯本地处理零大模型调用（需手动存入素材库）',
    accepts_label: '文档（PDF, DOCX, EPUB, MD, TXT）', accepts_material_types: ['text'],
    accepts_extensions: ['.pdf', '.docx'], uses_ai: false, ai_nodes_count: 0,
    batch_mode: 'single_first', ready: true, missing_plugins: [],
    nodes: [{ id: 'doc', plugin: 'doc-extract' }],
  },
  {
    id: 'recipe-video-keyframes', name: '视频高光画面 → 自动抽帧图集', category: 'av',
    summary: '转写并挑出关键片段，从原视频抽取高光帧生成图集（需本地 ffmpeg）',
    accepts_label: '视频文件（MP4, MOV, MKV, AVI, WEBM）', accepts_material_types: ['video'],
    accepts_extensions: ['.mp4'], uses_ai: true, ai_nodes_count: 1,
    batch_mode: 'single_first', ready: true, missing_plugins: [],
    nodes: [{ id: 'src', plugin: 'local-file' }, { id: 'fg', plugin: 'frame-grab' }],
  },
];

const PF_BLOCKED: PreflightPayload = {
  ok: true, pipeline_id: 'recipe-subtitle-to-article', pipeline_name: '字幕文件 → 重点切片与成稿',
  can_run: false,
  block_reason: '绑定的 10 项素材中无兼容文件（首节点仅支持 .srt/.vtt）',
  input_check: {
    total: 10, compatible: [],
    skipped: Array.from({ length: 10 }, (_, i) => ({
      id: `m${i}`, title: `封面图${i}.png`, type: 'image', reason: '首节点仅支持 .srt/.vtt',
    })),
    execution_note: '当前流水线每次处理 1 个文件，运行时将自动注入首条兼容项',
  },
  compute: {
    uses_ai: true, ai_nodes_count: 2, estimated_llm_calls: 2, ai_configured: true,
    routed_profiles: [{ node: 'ks', task: 'plugin_key_segment', profile: 'cloud-main' }],
    label: '含 2 个 AI 节点 · 约 2 次大模型调用',
  },
  safety: {
    mutates_source_materials: false, writes_preview_material: false,
    output_scope: 'preview_workspace',
    note: '产物仅生成在右侧预览区，绝不修改或覆盖你的原素材（需手动采纳）',
  },
  nodes_display: [
    { id: 'sub', plugin_id: 'subtitle', step_no: 1, display_title: '解析字幕段落',
      plain_desc: '把 .srt/.vtt 字幕拆成带时间轴的文字段落，不调用大模型',
      accepts_summary: '仅支持 .srt / .vtt 字幕', uses_ai: false, routed_profile: null,
      ports_raw: 'in: file/path → out: segments, number, string, file/path' },
    { id: 'ks', plugin_id: 'key-segment', step_no: 2, display_title: '挑出关键片段',
      plain_desc: '从转写段落里挑出最有信息量的片段', accepts_summary: '转写段落（segments）',
      uses_ai: true, routed_profile: 'cloud-main', ports_raw: 'in: segments → out: segments' },
  ],
  suggested_recipes: ['recipe-doc-extract'],
};

const PF_OK: PreflightPayload = {
  ...PF_BLOCKED,
  can_run: true,
  block_reason: null,
  input_check: {
    total: 2,
    compatible: [{ id: 'm1', title: '访谈字幕.srt', type: 'text', ext: '.srt' }],
    skipped: [{ id: 'm2', title: '封面图.png', type: 'image', reason: '首节点仅支持 .srt/.vtt' }],
    execution_note: '当前流水线每次处理 1 个文件',
  },
  suggested_recipes: [],
};

// ── ① 配方墙 ────────────────────────────────────────────

describe('S4① 官方配方卡墙（裸 #plugin-run 首屏 4 张卡）', () => {
  it('清单态渲染 4 张卡：算力徽章、单文件处理、打开预检/克隆微调', async () => {
    const doc = installDoc();
    const view = host('view-plugin-run');
    const pick = host('pr-pick');
    pick.hidden = false;
    view.appendChild(host('pr-flow'));
    view.appendChild(pick);
    const get = vi.fn<(path: string) => Promise<unknown>>(async () => ({ ok: true, recipes: RECIPES }));
    const navigate = vi.fn();

    const handle = mountPipelineRecipes({ doc, get, navigate });
    await flush();

    const wall = doc.getElementById('ms-plx-recipes');
    expect(wall).not.toBeNull();
    expect(wall!.text()).toContain('官方推荐场景配方');
    const cards = wall!.querySelectorAll('[data-recipe]');
    expect(cards).toHaveLength(4);
    expect(cards.map((c) => c.getAttribute('data-recipe'))).toEqual([
      'recipe-video-to-article', 'recipe-subtitle-to-article',
      'recipe-doc-extract', 'recipe-video-keyframes',
    ]);
    // 配方墙是 #pr-pick 的兄弟（经典 prPaint 重写 #pr-pick.innerHTML 碰不到它）
    expect(wall!.parentElement).toBe(pick.parentElement);
    expect(wall!.hidden).toBe(false);
    // 算力徽章 + 批量口径
    expect(wall!.text()).toContain('AI 推理 · 2 个 AI 节点');
    expect(wall!.text()).toContain('本地免费 · 0 次大模型调用');
    expect(wall!.text()).toContain('单文件处理');

    const open = wall!.querySelectorAll('[data-recipe-open]')[0]!;
    open.click();
    expect(navigate).toHaveBeenCalledWith('#plugin-run?id=recipe-video-to-article');
    handle?.destroy();
  });

  it('克隆微调走现役 POST /api/pipelines（confirm:true），成品进画布', async () => {
    const doc = installDoc();
    const pick = host('pr-pick');
    pick.hidden = false;
    const view = host('view-plugin-run');
    view.appendChild(pick);
    const get = vi.fn<(path: string) => Promise<unknown>>(async () => ({ recipes: RECIPES.slice(2, 3) }));
    const post = vi.fn<(path: string, body: unknown) => Promise<unknown>>(async () => ({ ok: true }));
    const navigate = vi.fn();
    const toast = vi.fn();
    mountPipelineRecipes({ doc, get, post, navigate, toast, cloneSuffix: () => 'ab12' });
    await flush();

    doc.getElementById('ms-plx-recipes')!.querySelectorAll('[data-recipe-clone]')[0]!.click();
    await flush();
    expect(post).toHaveBeenCalledTimes(1);
    const [path, body] = post.mock.calls[0] as unknown as [string, Record<string, unknown>];
    expect(path).toBe('/api/pipelines');
    expect(body).toMatchObject({
      id: 'recipe-doc-extract-ab12',
      name: '文档（PDF/Word/EPUB）→ 提取文本（微调副本）',
      nodes: [{ id: 'doc', plugin: 'doc-extract' }],
      confirm: true,
    });
    expect(navigate).toHaveBeenCalledWith('#plugin-run?id=recipe-doc-extract-ab12');
  });

  it('画布态（#pr-pick hidden）不拉配方；后端无路由时整墙静默退出', async () => {
    const doc = installDoc();
    const view = host('view-plugin-run');
    const pick = host('pr-pick');
    pick.hidden = true;
    view.appendChild(pick);
    const get = vi.fn<(path: string) => Promise<unknown>>(async () => ({ recipes: RECIPES }));
    mountPipelineRecipes({ doc, get });
    await flush();
    expect(get).not.toHaveBeenCalled();
    expect(doc.getElementById('ms-plx-recipes')?.hidden).toBe(true);

    const doc2 = installDoc();
    const view2 = host('view-plugin-run');
    const pick2 = host('pr-pick');
    view2.appendChild(pick2);
    const failing = vi.fn<(path: string) => Promise<unknown>>(async () => {
      throw new Error('未知路由: /api/pipelines/recipes');
    });
    mountPipelineRecipes({ doc: doc2, get: failing });
    await flush();
    expect(doc2.getElementById('ms-plx-recipes')).toBeNull();
  });

  it('纯函数：算力/输入口径与克隆 id', () => {
    expect(recipeCostLabel(RECIPES[0]!)).toBe('AI 推理 · 2 个 AI 节点');
    expect(recipeCostLabel(RECIPES[2]!)).toBe('本地免费 · 0 次大模型调用');
    expect(recipeAcceptsLabel({ ...RECIPES[0]!, accepts_label: '' })).toBe('video / audio');
    expect(recipeAcceptsLabel({ ...RECIPES[0]!, accepts_label: '', accepts_material_types: [] }))
      .toBe('未声明输入类型');
    expect(recipeOpenHash('recipe-doc-extract')).toBe('#plugin-run?id=recipe-doc-extract');
    expect(clonePipelineBody(RECIPES[2]!, 'x1').id).toBe('recipe-doc-extract-x1');
  });
});

// ── ②③ 透明预检卡 + 人话画布 ─────────────────────────────

describe('S4②③ 透明预检卡 + 人话节点卡 + 运行按钮门', () => {
  function scene(pf: PreflightPayload): {
    doc: ReturnType<typeof installDoc>;
    flow: FakeEl;
    runBtn: FakeEl;
    get: ReturnType<typeof vi.fn<(path: string) => Promise<unknown>>>;
  } {
    const doc = installDoc();
    const view = host('view-plugin-run');
    const flow = host('pr-flow');
    view.appendChild(flow);
    const runBtn = new FakeEl('button');
    runBtn.setAttribute('id', 'pr-run-btn');
    runBtn.textContent = '运行';
    view.appendChild(runBtn);
    vi.stubGlobal('window', {
      location: { hash: '#plugin-run?id=recipe-subtitle-to-article' },
      PR: { pipeId: 'recipe-subtitle-to-article', mode: 'pipe', steps: [] },
    });
    const get = vi.fn<(path: string) => Promise<unknown>>(async () => pf);
    return { doc, flow, runBtn, get };
  }

  it('0 兼容：预检卡列出跳过明细，运行按钮禁用置灰并给推荐配方一键切换', async () => {
    const { doc, flow, runBtn, get } = scene(PF_BLOCKED);
    const navigate = vi.fn();
    const handle = mountPipelinePreflight(['m0', 'm1'], { doc, get, navigate, storage: null });
    await flush();

    const card = doc.getElementById('ms-plx-pf') as FakeEl;
    // 预检卡是 #pr-flow 的前置兄弟
    expect(card.parentElement).toBe(flow.parentElement);
    expect(card.text()).toContain('运行前透明预检');
    expect(card.text()).toContain('⚠ 暂不可运行');
    expect(card.text()).toContain('绑定的 10 项素材中 0 项兼容 · 10 项跳过');
    expect(card.text()).toContain('含 2 个 AI 节点');
    expect(card.text()).toContain('绝不修改或覆盖你的原素材');
    expect(card.className).toContain('is-blocked');

    // ② 运行按钮：禁用 + 非警示主色 + 文案
    expect(runBtn.disabled).toBe(true);
    expect(runBtn.textContent).toBe('暂不可运行');
    expect(runBtn.className).toContain('ms-plx-run-blocked');
    expect(runBtn.getAttribute('title')).toContain('预检未通过');

    // ③ 推荐配方一键切换
    const sw = card.querySelector('[data-pf-switch]')!;
    expect(sw.getAttribute('data-pf-switch')).toBe('recipe-doc-extract');
    sw.click();
    expect(navigate).toHaveBeenCalledWith('#plugin-run?id=recipe-doc-extract');

    // 明细默认折叠；点开才出现 10 条跳过
    expect(card.text()).not.toContain('封面图0.png');
    card.querySelector('[data-pf-detail]')!.click();
    expect(doc.getElementById('ms-plx-pf')!.text()).toContain('封面图0.png');
    expect(doc.getElementById('ms-plx-pf')!.text()).toContain('首节点仅支持 .srt/.vtt');
    // 工程详情在 can_run=false 时默认展开，方便用户直接查看配置/选文件
    expect(flow.querySelector('[data-plx-eng]')?.textContent).toContain('工程详情 ▲');
    expect(flow.querySelector('[data-ms-plx-nodes]')?.text()).toContain('in: file/path');
    handle?.destroy();
  });

  it('can_run=false 且无绑定素材：不显示矛盾的「可直接运行」文案并默认展开工程详情', async () => {
    const pfEmptyBlocked: PreflightPayload = {
      ...PF_BLOCKED,
      input_check: { total: 0, compatible: [], skipped: [] },
      block_reason: '尚未勾选上游文档，也未指定本地文件',
    };
    const { doc, flow, get } = scene(pfEmptyBlocked);
    const handle = mountPipelinePreflight([], { doc, get, storage: null });
    await flush();
    const card = doc.getElementById('ms-plx-pf') as FakeEl;
    expect(card.text()).toContain('尚未勾选上游文档');
    expect(card.text()).not.toContain('可直接运行');
    expect(card.querySelector('.ms-plx-pf-label')).toBeNull();
    expect(flow.querySelector('[data-plx-eng]')?.textContent).toContain('工程详情 ▲');
    handle?.destroy();
  });

  it('can_run：运行按钮可用，预检卡非阻断态', async () => {
    const { doc, runBtn, get } = scene(PF_OK);
    mountPipelinePreflight([], { doc, get, storage: null });
    await flush();
    expect(runBtn.disabled).toBe(false);
    expect(runBtn.textContent).toBe('运行');
    expect(runBtn.className).not.toContain('ms-plx-run-blocked');
    const card = doc.getElementById('ms-plx-pf') as FakeEl;
    expect(card.text()).toContain('✓ 可以运行');
    expect(card.text()).toContain('绑定的 2 项素材中 1 项兼容 · 1 项跳过');
  });

  it('人话节点卡：中文标题 + 算力徽章；端口契约默认折叠在「工程详情」', async () => {
    const { doc, flow, get } = scene(PF_OK);
    mountPipelinePreflight([], { doc, get, storage: null });
    await flush();
    const wrap = flow.querySelector('[data-ms-plx-nodes]')!;
    expect(wrap).not.toBeNull();
    expect(wrap.text()).toContain('解析字幕段落');
    expect(wrap.text()).toContain('本地免费');
    expect(wrap.text()).toContain('挑出关键片段');
    expect(wrap.text()).toContain('AI 推理');
    // 工程详情默认折叠：端口契约不出现
    expect(wrap.text()).not.toContain('in: file/path');
    const eng = wrap.querySelector('[data-plx-eng]')!;
    expect(eng.textContent).toContain('工程详情 ▼');
    eng.click();
    expect(flow.querySelector('[data-ms-plx-nodes]')!.text()).toContain('in: file/path');
  });

  it('预检路由未接线（404）时整卡静默退出，经典画布零回归', async () => {
    const { doc, runBtn, get } = scene(PF_OK);
    get.mockRejectedValueOnce(new Error('未知路由: /api/pipelines/preflight'));
    mountPipelinePreflight([], { doc, get, storage: null });
    await flush();
    expect(doc.getElementById('ms-plx-pf')).toBeNull();
    expect(runBtn.disabled).toBe(false);
    expect(runBtn.textContent).toBe('运行');
  });

  it('过期响应丢弃：两次 refresh 只认最后一次（ticket 守卫）', async () => {
    const { doc, get } = scene(PF_BLOCKED);
    let releaseFirst: (v: PreflightPayload) => void = () => undefined;
    const first = new Promise<PreflightPayload>((r) => {
      releaseFirst = r;
    });
    get.mockImplementationOnce(() => first).mockResolvedValueOnce(PF_OK);
    const handle = mountPipelinePreflight([], { doc, get, storage: null });
    handle!.refresh(['a']);
    await flush();
    // 第二次已完成（PF_OK）；第一次的迟到响应不得覆盖
    releaseFirst(PF_BLOCKED);
    await flush();
    expect(doc.getElementById('ms-plx-pf')!.text()).toContain('✓ 可以运行');
  });

  it('GET 路径拼装与 run 按钮语义纯函数', () => {
    expect(preflightPath('p1', [])).toBe('/api/pipelines/preflight?id=p1');
    expect(preflightPath('p1', ['a', 'b'])).toBe('/api/pipelines/preflight?id=p1&mids=a%2Cb');
    expect(runButtonState(null)).toEqual({ disabled: false, label: '运行', title: '运行这条流水线' });
    expect(runButtonState(PF_OK).disabled).toBe(false);
    expect(runButtonState(PF_BLOCKED)).toMatchObject({ disabled: true, label: '暂不可运行' });
    expect(inputCheckLabel({ can_run: true })).toContain('未绑定上游素材');
    expect(inputCheckLabel({ can_run: false })).toBe('');
    expect(computeLabel({ can_run: true })).toContain('纯本地处理');
    expect(computeLabel({ can_run: true, compute: { uses_ai: true, ai_nodes_count: 3 } }))
      .toBe('含 3 个 AI 节点');
    expect(routingTargetsLabel(PF_BLOCKED)).toBe('目标档案：ks → cloud-main');
    expect(routingTargetsLabel({ can_run: true })).toBe('');
    expect(pipelineIdFromHash('#plugin-run?id=recipe-doc-extract')).toBe('recipe-doc-extract');
    expect(pipelineIdFromHash('#plugin-run?run=r1')).toBe('');
    expect(pipelineIdFromHash('#plugin-run?id=a%20b')).toBe('a b');
  });

  it('「工程详情」记忆键 ms:plx:detail 读写与坏 storage 容错', () => {
    const store: Record<string, string> = {};
    const storage = {
      getItem: (k: string) => store[k] ?? null,
      setItem: (k: string, v: string) => {
        store[k] = v;
      },
    };
    expect(readDetailOpen(storage)).toBe(false);
    storeDetailOpen(true, storage);
    expect(store[DETAIL_STORAGE_KEY]).toBe('1');
    expect(readDetailOpen(storage)).toBe(true);
    storeDetailOpen(false, storage);
    expect(readDetailOpen(storage)).toBe(false);
    const broken = {
      getItem: () => {
        throw new Error('denied');
      },
      setItem: () => {
        throw new Error('denied');
      },
    };
    expect(readDetailOpen(broken)).toBe(false);
    expect(() => storeDetailOpen(true, broken)).not.toThrow();
  });

  it('节点卡纯函数：算力徽章与运行态小字', () => {
    const doc = installDoc();
    const node = PF_BLOCKED.nodes_display![1]!;
    expect(nodeCostLabel(node)).toBe('AI 推理');
    expect(nodeCostLabel(PF_BLOCKED.nodes_display![0]!)).toBe('本地免费');
    expect(nodeStatusText({ status: 'ok' })).toBe('完成');
    expect(nodeStatusText({ status: 'failed' })).toBe('失败');
    expect(nodeStatusText(null)).toBe('');
    const card = renderNodeCard(doc, node, true, '完成') as FakeEl;
    expect(card.text()).toContain('挑出关键片段');
    expect(card.text()).toContain('cloud-main');
    expect(card.text()).toContain('完成');
  });
});

// ── ④ #material 送入弹窗前置过滤 ─────────────────────────

describe('S4④ #material 送入流水线弹窗前置过滤', () => {
  it('官方配方按素材类型前置：命中高亮推荐，不兼容灰显写明原因', () => {
    const picked = pickRecipesForTypes(RECIPES, ['video']);
    expect(picked.map((r) => r.id)).toEqual([
      'recipe-video-to-article', 'recipe-video-keyframes',
      'recipe-subtitle-to-article', 'recipe-doc-extract',
    ]);
    expect(picked.slice(0, 2).every((r) => r.compatible)).toBe(true);
    expect(picked[2]!.compatible).toBe(false);
    expect(picked[2]!.reason).toContain('不在它接受的范围内');
    expect(recipeBatchLabel(RECIPES[0]!)).toBe('单文件处理');
    expect(recipeBatchLabel({ ...RECIPES[0]!, batch_mode: undefined })).toBe('批量处理');
  });

  it('「兼容数」口径：逐素材累计类型命中（兼容 2/3 项）', () => {
    const picked = pickRecipesForTypes(RECIPES, ['video', 'audio', 'image']);
    const videoToArticle = picked.find((r) => r.id === 'recipe-video-to-article')!;
    expect(videoToArticle.compatibleCount).toBe(2); // video + audio 命中，image 不命中
    expect(videoToArticle.totalCount).toBe(3);
    const docExtract = picked.find((r) => r.id === 'recipe-doc-extract')!;
    expect(docExtract.compatibleCount).toBe(0);
    expect(docExtract.compatible).toBe(false);
  });

  it('文本素材：字幕/文档配方前置；空类型时按 ready 判定', () => {
    const text = pickRecipesForTypes(RECIPES, ['text']);
    expect(text.slice(0, 2).map((r) => r.id).sort()).toEqual([
      'recipe-doc-extract', 'recipe-subtitle-to-article',
    ]);
    const anyType = pickRecipesForTypes(RECIPES, []);
    expect(anyType.every((r) => r.compatible)).toBe(true);
    const withMissing = pickRecipesForTypes(
      [{ ...RECIPES[2]!, ready: false }],
      [],
    );
    expect(withMissing[0]!.compatible).toBe(false);
  });

  it('送入深链带 from=material&mids（画布页据此跑预检）', () => {
    expect(pipelineEntryHash('recipe-doc-extract', ['a', 'b'])).toBe(
      '#plugin-run?id=recipe-doc-extract&from=material&mids=a%2Cb',
    );
  });
});

// ── 双轨纪律（源码级） ────────────────────────────────────

describe('S4 双轨纪律：懒 chunk 与经典壳零接管', () => {
  const src = (rel: string): string =>
    readFileSync(resolve(__dirname, '..', rel), 'utf8');
  // 行数口径同 `wc -l`：末尾换行不计一行
  const lineCount = (rel: string): number => {
    const code = src(rel);
    return (code.endsWith('\n') ? code.slice(0, -1) : code).split('\n').length;
  };

  it('pipeline_bridge 对两块新 UI 只用动态 import()，零静态 import', () => {
    const code = src('pipeline_bridge.ts');
    expect(code).not.toMatch(/^import\s+.*pipeline_recipes_view/m);
    expect(code).not.toMatch(/^import\s+.*pipeline_preflight/m);
    expect(code).toContain("import('./pipeline_recipes_view')");
    expect(code).toContain("import('./pipeline_preflight')");
  });

  it('新块不接管 #pr-pick / #pr-flow 自有 DOM，只注入兄弟宿主', () => {
    const recipes = src('pipeline_recipes_view.ts');
    const pf = src('pipeline_preflight.ts');
    expect(recipes).toContain("getElementById('pr-pick')");
    expect(recipes).toContain('insertBefore(host, pick)');
    expect(recipes).not.toMatch(/pr-pick'\)\.innerHTML/);
    expect(pf).toContain("getElementById('pr-flow')");
    expect(pf).toContain('insertBefore(card, flow)');
  });

  it('pipeline_ux.css 前缀 .ms-plx-* 且带暗色跟随', () => {
    const css = src('pipeline_ux.css');
    expect(css).toContain('.ms-plx-recipe-card');
    expect(css).toContain('.ms-plx-pf');
    expect(css).toContain('html[data-theme="dark"]');
    expect(css).toContain('prefers-color-scheme: dark');
    // 前缀纪律：除注释外不出现裸 .pr- 覆盖（经典壳样式不被改写）
    const body = css.replace(/\/\*[\s\S]*?\*\//g, '');
    expect(body).not.toMatch(/(^|\})\s*\.pr-/);
  });

  it('material_books_panel 超 400 行门 → 弹窗已拆到 material_pipeline_picker', () => {
    const panel = src('material_books_panel.ts');
    expect(lineCount('material_books_panel.ts')).toBeLessThanOrEqual(400);
    expect(panel).toContain("from './material_pipeline_picker'");
    expect(panel).not.toContain("getElementById('mat-pipe-modal')?.remove()");
    const picker = src('material_pipeline_picker.ts');
    expect(picker).toContain('/api/pipelines/recipes');
    expect(picker).toContain('/api/pipelines');
  });

  it('新文件都在 ≤400 行硬门内（pipeline_bridge ≤380）', () => {
    const caps: Record<string, number> = {
      'pipeline_recipes_view.ts': 300,
      'pipeline_preflight.ts': 300,
      'pipeline_preflight_card.ts': 300,
      'pipeline_preflight_types.ts': 300,
      'pipeline_node_cards.ts': 300,
      'material_pipeline_picker.ts': 300,
      'pipeline_bridge.ts': 380,
      'material_books_panel.ts': 400,
    };
    for (const [rel, cap] of Object.entries(caps)) {
      expect(lineCount(rel), rel).toBeLessThanOrEqual(cap);
    }
  });

  it('pipeline_bridge 双形态接线：清单态装配方墙、画布态按 pipeId+mids 装预检（切管线或换绑素材都重挂）', () => {
    const code = src('pipeline_bridge.ts');
    expect(code).toContain('mountPipelineRecipes');
    expect(code).toContain('mountPipelinePreflight');
    // 重挂键含 mids（2026-12-10 真浏览器走查判例：同配方重送不同素材不能留旧卡）
    expect(code).toContain('preflightKey');
    expect(code).toContain("attributeFilter: ['hidden']");
    // 经典 prPaint 的 hidden 翻转是唯一驱动源（不改经典壳）
    expect(code).not.toContain('pr-pick\').innerHTML');
  });
});
