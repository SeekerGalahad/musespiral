/**
 * P2-2 多源证据对比矩阵前端面（懒加载 chunk：由 d1_panels / material_books_panel /
 * staging_tray_ui 动态 import，绝不进首屏 app.js——`app.js +0 B`）。core/*（api/dom）
 * 一律函数内动态 import；纯函数（预设列/载荷/徽标/表布局）可 vitest 直测。
 * 正典=素材架构 P2 详细设计 §3.3（配置态 + 轮询审阅态 + 二维矩阵表 + 双采纳）。
 */
import './evidence_matrix_modal.css';

export interface MatrixCell {
  status?: string;
  claim?: string;
  quote?: string;
  verification?: string;
  match_start?: number | null;
}
export interface MatrixRow {
  material_id: string;
  material_title?: string;
  row_status: string;
  cells?: Record<string, MatrixCell>;
}
export interface MatrixStats {
  rows_ok?: number;
  rows_failed?: number;
  found_cells?: number;
  verified_cells?: number;
  verified_ratio?: number;
}
export interface MatrixObj {
  topic?: string;
  columns?: Array<{ key: string; label: string }>;
  rows?: MatrixRow[];
  stats?: MatrixStats;
  summary_md?: string;
}
export interface MatrixMaterial {
  id: string;
  title?: string;
  highlights_count?: number;
}
export interface MatrixDeps {
  materialIds: string[];
  materials?: MatrixMaterial[];
  getJSON?: (path: string) => Promise<unknown>;
  postJSON?: (path: string, body: unknown) => Promise<unknown>;
  waitForJobImpl?: (jobId: string) => Promise<unknown>;
  toastImpl?: (msg: string, kind?: 'info' | 'ok' | 'err') => void;
}

/** 三套一键预设列（设计 §3.3：技术对比 / 学术论文 / 观点交锋）。 */
export const PRESET_COLUMNS: ReadonlyArray<{ name: string; columns: readonly string[] }> = [
  { name: '技术对比', columns: ['核心方法', '关键差异', '适用场景'] },
  { name: '学术论文', columns: ['研究问题', '方法', '结论', '局限'] },
  { name: '观点交锋', columns: ['主张', '论据'] },
];

/** 列输入（`|` 分隔）→ 去空白后的列标签数组。 */
export function columnsFromInput(text: string): string[] {
  return String(text ?? '')
    .split('|')
    .map((s) => s.trim())
    .filter(Boolean);
}

/** 提交载荷（confirm 闸门 + plan 名 + 素材 id + params 平铺）。 */
export function buildRunPayload(
  materialIds: string[], topic: string, columns: string[], includeSummary: boolean,
): Record<string, unknown> {
  return {
    confirm: true,
    plan: 'evidence_matrix_v1',
    material_ids: materialIds,
    params: { topic, columns: columns.join('|'), include_summary: includeSummary ? '1' : '0' },
  };
}

/** 采纳载荷（confirm 闸门 + run_id + target）。 */
export function adoptPayload(runId: string, target: 'material' | 'compose'): Record<string, unknown> {
  return { confirm: true, run_id: runId, target };
}

export type BadgeKind = 'ok' | 'warn' | 'muted' | 'err';
export const BADGES: Record<string, { icon: string; label: string; kind: BadgeKind }> = {
  verified: { icon: '🟢', label: '原文确认', kind: 'ok' },
  paraphrased: { icon: '🟡', label: 'AI 转述', kind: 'warn' },
  not_mentioned: { icon: '⚪', label: '原文未提及', kind: 'muted' },
  parse_error: { icon: '⚠', label: '解析失败', kind: 'err' },
};

/** 单元格核验徽标（坏行恒「解析失败」，其余按 verification 取态）。 */
export function cellBadge(cell: MatrixCell | undefined, rowStatus: string): { icon: string; label: string; kind: BadgeKind } {
  if (rowStatus !== 'ok') return BADGES.parse_error;
  return BADGES[cell?.verification ?? 'not_mentioned'] ?? BADGES.not_mentioned;
}

/** 全部行解析失败（rows_ok==0）→ 禁采纳（与后端 adopt 拒绝同口径）。 */
export function matrixCanAdopt(matrix: MatrixObj | null | undefined): boolean {
  return (matrix?.stats?.rows_ok ?? 0) >= 1;
}

const mk = (tag: string, cls?: string, text?: string): HTMLElement => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
};

/** 挂载证据矩阵弹层面板（配置态 + 轮询审阅态）；返回 destroy（解绑并清空 host）。 */
export function mountEvidenceMatrixModal(
  host: HTMLElement, deps: MatrixDeps,
): { destroy: () => void } {
  let destroyed = false;
  let includeSummary = true;
  let columns = [...PRESET_COLUMNS[0].columns];
  host.replaceChildren();

  // —— 配置态：已选素材 + 主题 + 预设列 + 列输入 + 综述开关 + 生成按钮 ——
  const configBox = mk('div', 'mx-config');
  const list = mk('div', 'mx-mats');
  for (const m of deps.materials ?? deps.materialIds.map((id): MatrixMaterial => ({ id }))) {
    const hint = m.highlights_count ? ` · ✨${m.highlights_count}` : '';
    list.append(mk('div', 'mx-mat', `${m.title || m.id}${hint}`));
  }
  const topicInput = mk('input', 'mx-topic') as HTMLInputElement;
  topicInput.placeholder = '主题（≤120 字）';
  const colInput = mk('input', 'mx-cols') as HTMLInputElement;
  colInput.value = columns.join('|');
  const presets = mk('div', 'mx-presets');
  for (const p of PRESET_COLUMNS) {
    const b = mk('button', 'mx-preset', p.name) as HTMLButtonElement;
    b.type = 'button';
    b.addEventListener('click', () => {
      columns = [...p.columns];
      colInput.value = columns.join('|');
    });
    presets.append(b);
  }
  const summaryToggle = mk('label', 'mx-summary');
  const summaryCb = mk('input') as HTMLInputElement;
  summaryCb.type = 'checkbox';
  summaryCb.checked = true;
  summaryCb.addEventListener('change', () => { includeSummary = summaryCb.checked; });
  summaryToggle.append(summaryCb, mk('span', undefined, '生成跨源分歧综述'));
  const submit = mk('button', 'mx-submit', '生成对比矩阵') as HTMLButtonElement;
  submit.type = 'button';
  configBox.append(list, topicInput, presets, colInput, summaryToggle, submit);

  const review = mk('div', 'mx-review');
  host.append(configBox, review);

  const toast = (msg: string, kind: 'ok' | 'err'): void => {
    void deps.toastImpl?.(msg, kind);
  };
  const getJSON = async (path: string): Promise<unknown> => {
    if (deps.getJSON) return deps.getJSON(path);
    return (await import('../core/api')).getJSON(path);
  };
  const postJSON = async (path: string, body: unknown): Promise<unknown> => {
    if (deps.postJSON) return deps.postJSON(path, body);
    return (await import('../core/api')).postJSON(path, body);
  };
  const waitForJob = async (jobId: string): Promise<unknown> => {
    if (deps.waitForJobImpl) return deps.waitForJobImpl(jobId);
    return (await import('../core/api')).waitForJob(jobId);
  };

  const renderMatrix = (matrix: MatrixObj | null, runId: string): void => {
    review.replaceChildren();
    if (!matrix) { review.append(mk('p', 'mx-empty', '暂无矩阵结果')); return; }
    const cols = matrix.columns ?? [];
    const table = mk('table', 'mx-table');
    const head = mk('tr');
    head.append(mk('th', undefined, '素材'));
    for (const c of cols) head.append(mk('th', undefined, c.label));
    table.append(head);
    for (const row of matrix.rows ?? []) {
      const tr = mk('tr');
      tr.append(mk('td', 'mx-mat', row.material_title || row.material_id));
      for (const c of cols) {
        const cell = (row.cells ?? {})[c.key];
        const badge = cellBadge(cell, row.row_status);
        const td = mk('td', `mx-cell mx-${badge.kind}`);
        td.append(mk('span', 'mx-badge', `${badge.icon} ${badge.label}`));
        td.append(mk('div', 'mx-claim', cell?.claim || cell?.quote || ''));
        if (cell?.quote) {
          const q = mk('div', 'mx-quote', cell.quote);
          q.hidden = true;
          td.addEventListener('click', () => { q.hidden = !q.hidden; });
          td.append(q);
        }
        tr.append(td);
      }
      table.append(tr);
    }
    review.append(table);
    const s = matrix.stats ?? {};
    review.append(mk('div', 'mx-stats',
      `核验率 ${Math.round((s.verified_ratio ?? 0) * 100)}% · 成功行 ${s.rows_ok ?? 0} / 失败 ${s.rows_failed ?? 0}`));
    if (matrix.summary_md) {
      const det = mk('details', 'mx-summary-md');
      det.append(mk('div', undefined, matrix.summary_md));
      review.append(det);
    }
    const canAdopt = matrixCanAdopt(matrix);
    const bar = mk('div', 'mx-adopt');
    for (const [target, label] of [['material', '📥 存为衍生素材'], ['compose', '✍ 带入创作工坊写稿']] as const) {
      const b = mk('button', 'mx-adopt-btn', label) as HTMLButtonElement;
      b.type = 'button';
      b.disabled = !canAdopt;
      b.addEventListener('click', async () => {
        try {
          await postJSON('/api/agent/adopt', adoptPayload(runId, target));
          toast(target === 'material' ? '已存为衍生素材' : '已带入创作工坊', 'ok');
        } catch (err) {
          toast(`采纳失败：${(err as Error).message}`, 'err');
        }
      });
      bar.append(b);
    }
    review.append(bar);
  };

  const review_run = async (runId: string, jobId: string): Promise<void> => {
    if (jobId) { try { await waitForJob(jobId); } catch { /* 轮询失败不阻断读 run */ } }
    const detail = (await getJSON(`/api/agent/runs?id=${encodeURIComponent(runId)}`)) as
      { matrix?: MatrixObj; run?: { matrix?: MatrixObj } };
    renderMatrix(detail?.run?.matrix ?? detail?.matrix ?? null, runId);
  };

  submit.addEventListener('click', async () => {
    const topic = topicInput.value.trim();
    const cols = columnsFromInput(colInput.value);
    if (!topic) { toast('请先填写主题', 'err'); return; }
    if (cols.length < 2 || cols.length > 4) { toast('列数须为 2-4', 'err'); return; }
    submit.disabled = true;
    try {
      const res = (await postJSON('/api/agent/run',
        buildRunPayload(deps.materialIds, topic, cols, includeSummary))) as
        { ok?: boolean; job_id?: string; run_id?: string; error?: string };
      if (res?.ok === false) throw new Error(res.error || '提交失败');
      if (!destroyed) await review_run(res.run_id ?? '', res.job_id ?? '');
    } catch (err) {
      toast(`生成失败：${(err as Error).message}`, 'err');
    } finally {
      submit.disabled = false;
    }
  });

  return { destroy: () => { destroyed = true; host.replaceChildren(); } };
}
