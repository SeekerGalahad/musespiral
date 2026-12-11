/**
 * Studio 2.0 Phase 1 · 分区 2–6 装配（Lane 2 / S3，正典 §4.2-3）。
 *
 *  - style（2）创作风格与提示词：风格资产编辑 + **Wave D-1「文风蒸馏」无损承接**
 *    （`#voice-distill-host` 租约移入）+ 宽幅双栏 Prompt 覆盖对比；
 *  - knowledge（3）知识库与外部桥接：宽幅零折行 KB 表 + MCP 配置一键复制 +
 *    **Wave E 移动配对抽屉**（`ctx.loaders.lanDropDrawer` 按需装载，设计 §3.1）；
 *  - publish / maintain / appearance（4–6）在 `settings_v2_sections_meta`。
 *
 * 每分区最多 1 个 `.btn-primary`（朱砂红主按钮单屏唯一）。
 */
import { btn, el, msgOf } from './settings_v2_dom';
import type {
  LegacyHostLease,
  PanelHandle,
  SettingsPanelCtx,
  SettingsPayload,
  SettingsSectionId,
  TabEnv,
} from './settings_v2_contract';
import { kbRootText, kbRows, mcpSnippet, type HealthView } from './settings_v2_model';
import {
  renderAppearanceSection,
  renderMaintainSection,
  renderPublishSection,
  type MetaEnv,
} from './settings_v2_sections_meta';

export interface SectionsHandle extends PanelHandle {
  refresh(): Promise<void>;
}

export function mountSettingsSection(
  id: SettingsSectionId,
  host: HTMLElement,
  ctx: SettingsPanelCtx,
): SectionsHandle {
  let closed = false;
  let payload: SettingsPayload | null = null;
  let health: HealthView | null = null;
  let loadError = '';
  const leases: LegacyHostLease[] = [];
  let styleHandle: { destroy(): void } | null = null;
  let capHandle: { destroy(): void } | null = null;

  const body = el('div', 'ms-set2-sec-body');
  host.replaceChildren(body);

  const head = (title: string, note?: string): void => {
    body.append(el('h3', 'ms-set2-h', title));
    if (note) body.append(el('p', 'ms-set2-note', note));
  };

  const adopt = (target: string): HTMLElement => {
    const lease = ctx.adoptLegacy(target);
    leases.push(lease);
    return lease.node;
  };

  const env: TabEnv & MetaEnv = {
    ctx,
    payload: () => payload,
    refresh: () => refresh(),
    isClosed: () => closed,
    health: () => health,
    adopt,
  };

  // ── 分区 2：创作风格与提示词 ────────────────────────────────────
  function styleSection(): void {
    const style = payload?.ai?.style;
    head('风格资产（style_samples.md）',
      `已沉淀写作习惯 ${Number(style?.habits_count ?? 0)} 条——保存后下次调用生效。`);
    const area = el('textarea', 'set-area ms-set2-area');
    area.setAttribute('rows', '8');
    area.value = String(style?.content ?? '');
    body.append(area);
    const row = el('div', 'ms-set2-row');
    const save = btn('btn btn-primary', '保存风格资产');
    save.addEventListener('click', () => {
      void ctx.postSettingsAi({ action: 'save_style', content: area.value })
        .then(() => {
          ctx.toast('风格资产已保存', 'ok');
          return refresh();
        })
        .catch((err: unknown) => ctx.toast(`保存失败：${msgOf(err)}`, 'err'));
    });
    row.append(save);
    body.append(row);

    head('从改稿历史蒸馏文风（Wave D-1 无损承接）',
      '样本不足时不会生成提案；蒸馏产出的禁用词/修辞/节奏条目需人工勾选后才写入。');
    const voiceHost = adopt('voice-distill-host');
    body.append(voiceHost);
    void ctx.loaders.voiceDistill()
      .then((mod) => {
        if (closed || !voiceHost.isConnected) return;
        if (voiceHost.childNodes.length) return; // 已有挂载内容不重复挂
        styleHandle = mod.mountVoiceDistill(voiceHost);
      })
      .catch((err: unknown) => ctx.toast(`文风蒸馏面板装载失败：${msgOf(err)}`, 'err'));

    const prompts = payload?.ai?.prompts;
    const overrides = prompts?.overrides ?? {};
    const tasks = prompts?.tasks ?? [];
    head('任务底座 Prompt 覆盖（宽幅双栏对比）',
      '左列说明当前生效来源，右列你的覆盖文件内容；保存即整体覆盖该任务的底座模板。');
    const pickRow = el('div', 'ms-set2-row');
    const sel = el('select');
    sel.setAttribute('data-ms-set2-prompt-task', '1');
    for (const task of tasks) {
      const opt = el('option', '', task + (overrides[task] ? '（已覆盖）' : ''));
      opt.value = task;
      sel.append(opt);
    }
    if (tasks.length) sel.value = tasks[0]; // 显式落首项（不依赖浏览器 select 缺省语义）
    pickRow.append(sel);
    body.append(pickRow);

    const grid = el('div', 'ms-set2-compare');
    const builtin = el('div', 'ms-set2-compare-col');
    builtin.append(el('h4', 'ms-set2-h4', '当前生效来源'));
    const builtinNote = el('p', 'ms-set2-note', '');
    builtin.append(builtinNote);
    const mine = el('div', 'ms-set2-compare-col');
    mine.append(el('h4', 'ms-set2-h4', '你的覆盖'));
    const promptArea = el('textarea', 'set-area ms-set2-area');
    promptArea.setAttribute('rows', '10');
    mine.append(promptArea);
    grid.append(builtin, mine);
    body.append(grid);

    const applyTask = (): void => {
      const task = sel.value;
      const text = String(overrides[task] ?? '');
      builtinNote.textContent = text
        ? `该任务已有覆盖文件 prompts.d/${task}.txt（右列为当前内容）`
        : `内置缺省生效（可用插槽：${(prompts?.slots ?? []).join(' ') || '—'}）`;
      promptArea.value = text;
    };
    sel.addEventListener('change', applyTask);
    applyTask();

    const promptRow = el('div', 'ms-set2-row');
    const savePrompt = btn('btn', '保存覆盖');
    savePrompt.addEventListener('click', () => {
      void ctx.postSettingsAi({ action: 'save_prompt', task: sel.value, content: promptArea.value })
        .then(() => {
          ctx.toast('覆盖已保存', 'ok');
          return refresh();
        })
        .catch((err: unknown) => ctx.toast(`保存失败：${msgOf(err)}`, 'err'));
    });
    promptRow.append(savePrompt);
    body.append(promptRow);
  }

  // ── 分区 3：知识库与外部桥接 ────────────────────────────────────
  function knowledgeSection(): void {
    head('知识库根与子源', kbRootText(payload));
    const table = el('table', 'ms-set2-table ms-set2-kb');
    const trh = el('tr');
    for (const h of ['key', '标签', '根内相对路径', '状态']) trh.append(el('th', 'nowrap', h));
    table.append(trh);
    const rows = kbRows(payload);
    if (!rows.length) {
      const tr = el('tr');
      const td = el('td', 'ms-set2-note', '无子源（扫描回退根本身）');
      td.setAttribute('colspan', '4');
      tr.append(td);
      table.append(tr);
    }
    for (const row of rows) {
      const tr = el('tr');
      tr.append(el('td', 'nowrap', row.key), el('td', 'nowrap', row.label));
      tr.append(el('td', 'nowrap ms-set2-url', row.relpath));
      tr.append(el('td', 'nowrap', row.missing ? '缺失' : row.state));
      table.append(tr);
    }
    body.append(table);
    body.append(el('p', 'ms-set2-note',
      '根目录与子源的增删改走「保存 KB 设置」确认动作；信息源连接与采集在「源中枢」(#sources)。'));

    const snippet = mcpSnippet(payload);
    head('MCP 配置（外部客户端桥接）', '只读工具集与候选工具集分开授权；配置串可一键复制。');
    const card = el('div', 'ms-set2-card');
    const line = el('code', 'ms-set2-code', snippet.line);
    const copyRow = el('div', 'ms-set2-row');
    const copy = btn('btn', '复制配置');
    copy.addEventListener('click', () => {
      const text = `${snippet.line}\n# 候选工具：${snippet.command} ${snippet.argsCandidates.join(' ')}`;
      void (async () => {
        try {
          if (typeof navigator !== 'undefined' && navigator.clipboard) {
            await navigator.clipboard.writeText(text);
            ctx.toast('MCP 配置已复制', 'ok');
          } else {
            ctx.toast('当前环境不支持剪贴板——请手动复制下方命令', 'info');
          }
        } catch (err) {
          ctx.toast(`复制失败：${msgOf(err)}`, 'err');
        }
      })();
    });
    copyRow.append(copy);
    card.append(line, copyRow);
    body.append(card);

    // ── Wave E（2026-12-11）：移动端传书与碎片捕获的桌面设置入口 ──
    // 按需经 d1_panels 枢纽装载移动配对抽屉（懒 chunk，app.js +0 B；设计 §3.1
    // capture_drawer 行——六分区表不动，挂点=分区 3「知识库与外部桥接」）。
    head('移动端传书与碎片捕获', '手机经 /m 扫码/输码配对后局域网传书与随手剪藏；此处查看配对码、来源白名单与未读捕获收件箱。');
    const capHost = el('div');
    body.append(capHost);
    void ctx.loaders.lanDropDrawer()
      .then((mod) => {
        if (closed || !capHost.isConnected || capHost.childNodes.length) return;
        capHandle = mod.mountCaptureDrawer(capHost);
      })
      .catch((err: unknown) => ctx.toast(`捕获抽屉装载失败：${msgOf(err)}`, 'err'));
  }

  const renderers: Record<'style' | 'knowledge' | 'publish' | 'maintain' | 'appearance', () => void> = {
    style: styleSection,
    knowledge: knowledgeSection,
    publish: () => renderPublishSection(body, env),
    maintain: () => renderMaintainSection(body, env),
    appearance: () => renderAppearanceSection(body, env),
  };

  function paint(): void {
    styleHandle?.destroy();
    styleHandle = null;
    capHandle?.destroy();
    capHandle = null;
    for (const lease of leases.splice(0)) lease.release();
    body.replaceChildren();
    if (id === 'ai') return; // 分区 1 由 settings_v2_ai 独占
    renderers[id]();
    if (loadError) body.append(el('p', 'ms-set2-error', `设置读取失败：${loadError}`));
  }

  async function refresh(): Promise<void> {
    try {
      payload = await ctx.getSettings();
      loadError = '';
    } catch (err) {
      payload = null;
      loadError = msgOf(err);
    }
    if (id === 'publish') {
      try {
        health = await ctx.api.getJSON<HealthView>('/api/health');
      } catch {
        health = null;
      }
    }
    if (!closed) paint();
  }

  void refresh();
  return {
    refresh,
    destroy: () => {
      closed = true;
      styleHandle?.destroy();
      styleHandle = null;
      capHandle?.destroy();
      capHandle = null;
      for (const lease of leases.splice(0)) lease.release();
      host.replaceChildren();
    },
  };
}
