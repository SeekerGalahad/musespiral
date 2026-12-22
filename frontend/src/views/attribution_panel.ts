/**
 * 洞察页发布归因。只在进入洞察时装载，不进首屏 app.js。
 */

import { getJSON, postJSON } from '../core/api';
import { showToast } from '../core/dom';
import { stagingTray } from '../core/staging_tray';
import './attribution_panel.css';

export interface OutlierRow {
  title?: string;
  article?: string;
  outlier_ratio?: number;
  band?: string;
  platform?: string;
}

export interface DimensionBucket {
  value?: string;
  count?: number;
  avg_ratio?: number;
  median_metric?: number;
  breakout_count?: number;
}

export interface Suggestion {
  title?: string;
  rationale?: string;
  action_hint?: string;
}

export interface AttributionPayload {
  ok?: boolean;
  days?: number;
  sufficient?: boolean;
  reason?: string;
  sample_count?: number;
  top_outliers?: OutlierRow[];
  dimensions?: Record<string, DimensionBucket[]>;
  title_style_weights?: Record<string, number>;
}

const STYLE_LABELS: Record<string, string> = {
  question: '问题式', number: '数字式', emotion: '情绪式', plain: '平述式',
};

const DIM_LABELS: Record<string, string> = {
  title_style: '标题风格',
  word_bucket: '篇幅档位',
  slop_bucket: 'AI 腔档位',
  style_lock: '文风锁定',
  beat_template: '节拍模板',
  radar_trending: '热点题材',
};

export const emptyAttributionText = (payload: AttributionPayload): string => {
  if (payload.sufficient) return '';
  return payload.reason || `带阅读数据的样本 ${payload.sample_count ?? 0} 篇，还不够 5 篇`;
};

export const suggestionTrayInput = (item: Suggestion) => ({
  id: `attr:${item.title ?? ''}`,
  kind: 'prompt' as const,
  title: String(item.title ?? ''),
  subtitle: String(item.action_hint ?? ''),
  ref: { source: 'attribution' },
});

export const formatDimensionRows = (
  dims: Record<string, DimensionBucket[]> | undefined,
): Array<{ dim: string; value: string; count: number; avgRatio: string; breakouts: number }> => {
  if (!dims) return [];
  const rows: Array<{ dim: string; value: string; count: number; avgRatio: string; breakouts: number }> = [];
  for (const [key, buckets] of Object.entries(dims)) {
    const label = DIM_LABELS[key] ?? key;
    for (const b of buckets ?? []) {
      rows.push({
        dim: label,
        value: String(b.value ?? 'unknown'),
        count: Number(b.count ?? 0),
        avgRatio: `${Number(b.avg_ratio ?? 0).toFixed(2)}x`,
        breakouts: Number(b.breakout_count ?? 0),
      });
    }
  }
  return rows;
};

export function mountAttributionPanel(
  host: HTMLElement,
  opts?: { days?: number },
): { destroy: () => void } {
  let ticket = 0;
  const days = Number(opts?.days || 90);
  host.replaceChildren();
  const summary = document.createElement('p');
  summary.className = 'attr-summary';
  const weightsLine = document.createElement('p');
  weightsLine.className = 'attr-summary';
  weightsLine.hidden = true;
  const list = document.createElement('div');
  list.className = 'attr-list';
  const tableHost = document.createElement('div');
  tableHost.className = 'attr-dims';
  const actionsRow = document.createElement('div');
  actionsRow.className = 'attr-actions';
  const brief = document.createElement('button');
  brief.type = 'button';
  brief.className = 'btn';
  brief.textContent = '生成下周建议';
  const importBtn = document.createElement('button');
  importBtn.type = 'button';
  importBtn.className = 'btn btn-ghost';
  importBtn.textContent = '📊 导入表现报表 (CSV/Excel)';
  const fileInput = document.createElement('input');
  fileInput.type = 'file';
  fileInput.accept = '.csv,.tsv,.xlsx';
  fileInput.hidden = true;
  actionsRow.append(brief, importBtn, fileInput);
  const ideas = document.createElement('div');
  ideas.className = 'attr-list';
  host.append(summary, weightsLine, list, tableHost, actionsRow, ideas);

  const renderDimensions = (dims: Record<string, DimensionBucket[]> | undefined): void => {
    tableHost.replaceChildren();
    const rows = formatDimensionRows(dims);
    if (!rows.length) return;
    const table = document.createElement('table');
    table.className = 'attr-table';
    const thead = document.createElement('thead');
    const hr = document.createElement('tr');
    for (const col of ['维度', '取值', '样本', '平均倍率', '爆款']) {
      const th = document.createElement('th');
      th.textContent = col;
      hr.append(th);
    }
    thead.append(hr);
    const tbody = document.createElement('tbody');
    for (const r of rows) {
      const tr = document.createElement('tr');
      for (const cell of [r.dim, r.value, String(r.count), r.avgRatio, String(r.breakouts)]) {
        const td = document.createElement('td');
        td.textContent = cell;
        tr.append(td);
      }
      tbody.append(tr);
    }
    table.append(thead, tbody);
    tableHost.append(table);
  };

  const paint = (payload: AttributionPayload): void => {
    const empty = emptyAttributionText(payload);
    summary.textContent = empty || `近 ${payload.days ?? days} 天 · 样本 ${payload.sample_count ?? 0} 篇`;
    const entries = Object.entries(payload.title_style_weights ?? {});
    if (entries.length) {
      weightsLine.hidden = false;
      weightsLine.textContent =
        '标题风格选题加权：' +
        entries.map(([k, v]) => `${STYLE_LABELS[k] ?? k} ${Number(v).toFixed(2)}x`).join(' · ');
    } else {
      weightsLine.hidden = true;
      weightsLine.textContent = '';
    }
    list.replaceChildren();
    tableHost.replaceChildren();
    if (empty) return;
    for (const row of payload.top_outliers ?? []) {
      const line = document.createElement('p');
      line.className = 'attr-row';
      const ratio = Number(row.outlier_ratio ?? 0).toFixed(1);
      const label = row.title || row.article || '未命名';
      line.textContent = `${label} · ${ratio}x${row.platform ? ` · ${row.platform}` : ''}`;
      list.append(line);
    }
    renderDimensions(payload.dimensions);
  };

  const load = async (): Promise<void> => {
    const mine = ++ticket;
    const payload = await getJSON<AttributionPayload>(`/api/insight/attribution?days=${encodeURIComponent(String(days))}`);
    if (mine !== ticket || !host.isConnected) return;
    paint(payload);
  };

  importBtn.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', () => {
    const file = fileInput.files?.[0];
    fileInput.value = '';
    if (!file) return;
    if (file.size > 4 * 1024 * 1024) {
      showToast('报表文件超过 4 MB 上限，请裁剪后导入', 'err');
      return;
    }
    importBtn.disabled = true;
    const isXlsx = file.name.toLowerCase().endsWith('.xlsx');
    const reader = new FileReader();
    reader.onload = () => {
      const body: Record<string, unknown> = { confirm: true, action: 'import_metrics', days, platform: 'mp' };
      if (isXlsx) {
        const rawUrl = String(reader.result ?? '');
        body.xlsx_b64 = rawUrl.includes(',') ? rawUrl.split(',', 2)[1] : rawUrl;
      } else {
        body.csv_text = String(reader.result ?? '');
      }
      void postJSON<{ ok?: boolean; imported?: number; matched_existing?: number }>(
        '/api/insight/attribution_brief',
        body,
      ).then((res) => {
        showToast(`已导入 ${res.imported ?? 0} 条表现记录（匹配已有发布 ${res.matched_existing ?? 0} 篇）`, 'ok');
        return load();
      }).catch((err: unknown) => {
        showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }).finally(() => {
        if (host.isConnected) importBtn.disabled = false;
      });
    };
    reader.onerror = () => {
      importBtn.disabled = false;
      showToast('读取报表文件失败', 'err');
    };
    if (isXlsx) reader.readAsDataURL(file);
    else reader.readAsText(file, 'utf-8');
  });

  brief.addEventListener('click', () => {
    const mine = ++ticket;
    brief.disabled = true;
    void postJSON<{ ok?: boolean; error?: string; suggestions?: Suggestion[] }>(
      '/api/insight/attribution_brief',
      { confirm: true, days },
    ).then((out) => {
      if (mine !== ticket || !host.isConnected) return;
      ideas.replaceChildren();
      if (out.ok === false) {
        summary.textContent = String(out.error ?? '样本不足');
        return;
      }
      for (const item of out.suggestions ?? []) {
        const row = document.createElement('div');
        row.className = 'attr-row attr-idea';
        const textBox = document.createElement('div');
        textBox.className = 'attr-idea-body';
        const name = document.createElement('strong');
        name.textContent = String(item.title ?? '');
        textBox.append(name);
        if (item.rationale) {
          const rat = document.createElement('p');
          rat.className = 'attr-rationale';
          rat.textContent = item.rationale;
          textBox.append(rat);
        }
        if (item.action_hint) {
          const hint = document.createElement('p');
          hint.className = 'attr-hint';
          hint.textContent = item.action_hint;
          textBox.append(hint);
        }
        const add = document.createElement('button');
        add.type = 'button';
        add.className = 'btn';
        add.textContent = '加入创作篮';
        add.addEventListener('click', () => {
          if (!item.title) return;
          stagingTray.add(suggestionTrayInput(item));
        });
        row.append(textBox, add);
        ideas.append(row);
      }
    }).catch((err: unknown) => {
      if (mine !== ticket || !host.isConnected) return;
      summary.textContent = err instanceof Error ? err.message : '建议生成失败';
    }).finally(() => {
      if (host.isConnected) brief.disabled = false;
    });
  });

  void load().catch((err: unknown) => {
    if (!host.isConnected) return;
    summary.textContent = err instanceof Error ? err.message : '归因读取失败';
  });
  return { destroy: () => { ticket += 1; host.replaceChildren(); } };
}
