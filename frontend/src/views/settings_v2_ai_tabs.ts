/**
 * Studio 2.0 Phase 1 · 分区 1「AI 算力与预算」——四个能力 Tab（Lane 2 / S3）。
 *
 * 单文件 ≤320 行纪律下的拆分：本文件只放四个 Tab 的渲染函数（建 DOM + 绑动作），
 * 装配与 Tab 状态机在 `settings_v2_ai.ts`；纯模型在 `settings_v2_model.ts`。
 */
import { btn, el, msgOf } from './settings_v2_dom';
import type { SettingsPayload, TabEnv } from './settings_v2_contract';
import { PROFILE_STATE_LABEL, isPlaceholderEndpoint, profileRows, profileState } from './settings_v2_model';

const staleBadge = (): HTMLSpanElement => {
  const b = el('span', 'ms-set2-error', '测试占位/不可达');
  b.setAttribute('data-ms-set2-stale', '1');
  b.setAttribute('style', 'margin-left:6px;padding:1px 6px;border:1px solid currentColor;border-radius:4px;font-size:11px;');
  return b;
};

const tableHead = (labels: string[]): HTMLTableRowElement => {
  const tr = el('tr');
  for (const h of labels) tr.append(el('th', 'nowrap', h));
  return tr;
};

const wrapTable = (table: HTMLTableElement): HTMLDivElement => {
  const box = el('div', 'ms-set2-table-scroll');
  box.append(table);
  return box;
};

const kvRows = (table: HTMLTableElement, pairs: Array<[string, string]>): void => {
  for (const [k, v] of pairs) {
    const tr = el('tr');
    tr.append(el('th', 'nowrap', k), el('td', 'nowrap ms-set2-url', v));
    table.append(tr);
  }
};

const PRESET_BUTTONS = [
  { id: 'local_hybrid', label: '本地免费 + 云端主笔' },
  { id: 'cloud_quality', label: '全部走主笔档案' },
] as const;

// ── Tab 1：文本对话 ──────────────────────────────────────────────────

export function renderChatTab(body: HTMLElement, env: TabEnv, openPreset: (id: string) => void): void {
  const payload: SettingsPayload | null = env.payload();
  const ap = payload?.ai?.profiles;
  const groups = ap?.routing_groups ?? [];
  const rows = profileRows(payload);
  body.append(el('h3', 'ms-set2-h', '文本对话档案'));
  body.append(el('p', 'ms-set2-note', 'key 永不回显：只显示三态。本机回环端点免凭据即可用。'));
  const table = el('table', 'ms-set2-table');
  table.append(tableHead(['档案', 'base_url', '模型', '凭据', '算力']));
  if (!rows.length) {
    const tr = el('tr');
    const td = el('td', 'ms-set2-note', '尚无档案——用下方表单新建，或运行 CLI 配置');
    td.setAttribute('colspan', '5');
    tr.append(td);
    table.append(tr);
  }
  for (const row of rows) {
    const tr = el('tr');
    tr.append(el('td', 'nowrap', row.name + (row.isDefault ? ' ★' : '')));
    const urlTd = el('td', 'nowrap ms-set2-url', row.baseUrl || '—');
    if (row.baseUrl) urlTd.setAttribute('title', row.baseUrl);
    if (row.stale) urlTd.append(staleBadge());
    tr.append(urlTd);
    const modelTd = el('td', 'nowrap ms-set2-model', row.model || '—');
    if (row.model) modelTd.setAttribute('title', row.model);
    tr.append(modelTd);
    tr.append(el('td', 'nowrap', PROFILE_STATE_LABEL[row.state]));
    tr.append(el('td', 'nowrap', row.local ? '本机免费' : '云端'));
    table.append(tr);
  }
  body.append(wrapTable(table));

  const form = el('div', 'ms-set2-row');
  const name = el('input', 'input');
  name.setAttribute('placeholder', '档案名');
  const url = el('input', 'input');
  url.setAttribute('placeholder', 'base_url');
  const model = el('input', 'input');
  model.setAttribute('placeholder', '模型');
  const key = el('input', 'input');
  key.setAttribute('placeholder', 'API Key（空=保留旧值）');
  key.setAttribute('type', 'password');
  const save = btn('btn', '保存档案');
  save.addEventListener('click', () => {
    void env.ctx.postSettingsAi({
      action: 'save_profile',
      name: name.value.trim(),
      base_url: url.value.trim(),
      model: model.value.trim(),
      ...(key.value ? { api_key: key.value } : {}),
    }).then(() => {
      env.ctx.toast('档案已保存（下次调用生效）', 'ok');
      return env.refresh();
    }).catch((err: unknown) => env.ctx.toast(`保存失败：${msgOf(err)}`, 'err'));
  });
  form.append(name, url, model, key, save);
  body.append(form);

  body.append(el('h3', 'ms-set2-h', '四场景分组路由'));
  body.append(el('p', 'ms-set2-note', '每组一次改动覆盖该组全部任务；点「保存场景路由」才写盘。'));
  const routeTable = el('table', 'ms-set2-table');
  routeTable.append(tableHead(['场景', '说明', '任务数', '当前档案', '改为']));
  const pending: Record<string, string> = {};
  for (const group of groups) {
    const tr = el('tr');
    tr.append(el('td', 'nowrap', group.label + (group.mixed ? '（混合）' : '')));
    tr.append(el('td', 'ms-set2-desc', String(group.desc ?? '')));
    tr.append(el('td', 'nowrap', String(group.tasks.length)));
    tr.append(el('td', 'nowrap', String(group.current_profile ?? '—')));
    const sel = el('select');
    sel.setAttribute('data-ms-set2-group', group.id);
    sel.append(el('option', '', `（沿用默认：${ap?.default ?? '—'}）`));
    for (const row of rows) {
      const opt = el('option', '', row.name);
      opt.value = row.name;
      if (row.name === (group.current_profile ?? '')) opt.selected = true;
      sel.append(opt);
    }
    sel.addEventListener('change', () => {
      pending[group.id] = sel.value;
    });
    const cell = el('td', 'nowrap');
    cell.append(sel);
    tr.append(cell);
    routeTable.append(tr);
  }
  body.append(wrapTable(routeTable));

  const presetRow = el('div', 'ms-set2-row');
  for (const preset of PRESET_BUTTONS) {
    const b = btn('btn', preset.label);
    b.setAttribute('data-ms-set2-preset', preset.id);
    b.addEventListener('click', () => openPreset(preset.id));
    presetRow.append(b);
  }
  const apply = btn('btn btn-primary', '保存场景路由');
  apply.addEventListener('click', () => {
    const routes: Record<string, string> = {};
    for (const group of groups) {
      const chosen = pending[group.id];
      if (!chosen) continue;
      for (const task of group.tasks) routes[task] = chosen;
    }
    if (!Object.keys(routes).length) {
      env.ctx.toast('没有改动：先在「改为」列选择档案', 'info');
      return;
    }
    void env.ctx.postSettingsAi({ action: 'set_routes_batch', routes })
      .then(() => {
        env.ctx.toast('场景路由已保存', 'ok');
        return env.refresh();
      })
      .catch((err: unknown) => env.ctx.toast(`保存失败：${msgOf(err)}`, 'err'));
  });
  presetRow.append(apply);
  body.append(presetRow);

  const adv = el('details', 'ms-set2-adv');
  adv.append(el('summary', '', `高级：全部单任务路由（${ap?.tasks?.length ?? 0} 项）`));
  const advTable = el('table', 'ms-set2-table');
  advTable.append(tableHead(['任务', '生效档案']));
  for (const task of ap?.tasks ?? []) {
    const tr = el('tr');
    tr.append(el('td', 'nowrap', task), el('td', 'nowrap', String(ap?.routing?.[task] ?? '（默认）')));
    advTable.append(tr);
  }
  adv.append(advTable);
  body.append(adv);
}

// ── Tab 2：图像生成 ──────────────────────────────────────────────────

export function renderImageTab(body: HTMLElement, env: TabEnv): void {
  const media = env.payload()?.ai?.media;
  body.append(el('h3', 'ms-set2-h', '图像生成档案'));
  body.append(el('p', 'ms-set2-note', '与文本对话档案完全隔离（独立命名空间），绝不混用任务路由。'));
  const table = el('table', 'ms-set2-table');
  table.append(tableHead(['档案', 'base_url', '模型', '凭据']));
  const names = Object.keys(media?.profiles ?? {});
  for (const n of names) {
    const p = media?.profiles?.[n] ?? {};
    const tr = el('tr');
    tr.append(el('td', 'nowrap', n + (n === media?.default ? ' ★' : '')));
    const urlStr = String(p.base_url ?? '—');
    const urlTd = el('td', 'nowrap ms-set2-url', urlStr);
    if (p.base_url) urlTd.setAttribute('title', urlStr);
    if (isPlaceholderEndpoint(p.base_url)) urlTd.append(staleBadge());
    tr.append(urlTd);
    const modelStr = String(p.model ?? '—');
    const modelTd = el('td', 'nowrap ms-set2-model', modelStr);
    if (p.model) modelTd.setAttribute('title', modelStr);
    tr.append(modelTd);
    tr.append(el('td', 'nowrap', PROFILE_STATE_LABEL[profileState(p)]));
    table.append(tr);
  }
  if (!names.length) {
    const tr = el('tr');
    const td = el('td', 'ms-set2-note', '尚无图像档案（默认走本机合成）');
    td.setAttribute('colspan', '4');
    tr.append(td);
    table.append(tr);
  }
  body.append(wrapTable(table));

  const row = el('div', 'ms-set2-row');
  const create = btn('btn btn-primary', '新建图像档案');
  create.addEventListener('click', () => {
    const inputs: Record<string, HTMLInputElement> = {};
    const fields: Array<[string, string, string]> = [
      ['name', '档案名', ''], ['base_url', 'base_url', ''],
      ['model', '模型', ''], ['api_key', 'API Key（空=保留旧值）', 'password'],
    ];
    env.ctx.openModal({
      title: '新建图像档案',
      confirmLabel: '保存',
      build: (b) => {
        for (const [k, label, type] of fields) {
          const input = el('input', 'input');
          if (type) input.setAttribute('type', type);
          input.setAttribute('placeholder', label);
          input.setAttribute('data-ms-set2-field', k);
          inputs[k] = input;
          b.append(input);
        }
      },
      onConfirm: async () => {
        await env.ctx.postSettingsAi({
          action: 'save_media_profile',
          name: inputs.name?.value.trim() ?? '',
          base_url: inputs.base_url?.value.trim() ?? '',
          model: inputs.model?.value.trim() ?? '',
          ...(inputs.api_key?.value ? { api_key: inputs.api_key.value } : {}),
        });
        env.ctx.toast('图像档案已保存', 'ok');
        await env.refresh();
      },
    });
  });
  row.append(create);
  body.append(row);
}

// ── Tab 3：向量检索 ──────────────────────────────────────────────────

function reindexBlock(body: HTMLElement, env: TabEnv): void {
  const row = el('div', 'ms-set2-row');
  const rebuild = btn('btn btn-primary', '重建向量索引');
  const status = el('span', 'ms-set2-note', '');
  rebuild.addEventListener('click', () => {
    rebuild.disabled = true;
    status.textContent = '正在重建…';
    void env.ctx.api.postJSON<Record<string, unknown>>('/api/materials/reindex', { confirm: true })
      .then((out) => {
        status.textContent =
          `重建完成：新嵌入 ${Number(out.indexed ?? 0)} 条 · 未变 ${Number(out.skipped_unchanged ?? 0)} 条`;
        env.ctx.toast('向量索引已重建', 'ok');
      })
      .catch((err: unknown) => {
        status.textContent = msgOf(err);
        env.ctx.toast(`重建失败：${msgOf(err)}`, 'err');
      })
      .finally(() => {
        if (!env.isClosed()) rebuild.disabled = false;
      });
  });
  row.append(rebuild, status);
  body.append(row);
}

export function renderVectorTab(body: HTMLElement, env: TabEnv): void {
  const emb = env.payload()?.embedding;
  body.append(el('h3', 'ms-set2-h', '向量检索（本机 embedding）'));
  const table = el('table', 'ms-set2-table');
  kvRows(table, [['本机端点', String(emb?.host ?? '—')], ['模型', String(emb?.model ?? '—')]]);
  body.append(table);
  body.append(el('p', 'ms-set2-note',
    emb?.install_hint ?? '未安装时不阻塞写作——语义检索自动降级为关键词。'));
  reindexBlock(body, env);
}

// ── Tab 4：语音合成 ──────────────────────────────────────────────────

export function renderTtsTab(body: HTMLElement, env: TabEnv): void {
  const tts = env.payload()?.tts;
  body.append(el('h3', 'ms-set2-h', '语音合成'));
  const table = el('table', 'ms-set2-table');
  kvRows(table, [
    ['引擎', String(tts?.engine ?? '—')],
    ['音色数', String(tts?.voices_count ?? '—')],
    ['本地端点', String(tts?.local_endpoint ?? '（使用内置引擎，无需配置）')],
  ]);
  body.append(table);
  body.append(el('p', 'ms-set2-note', '朗读合成是显式动作（消耗算力），在文章视图按需触发。'));
}
