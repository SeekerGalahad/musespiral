/**
 * `#prompts` 视图纯渲染模板（prompts/index.ts 内部拆分）。
 */

import { escHtml } from '../../core/dom';
import type { PromptCopilotCandidate, PromptListItem, PromptRecord } from './api';
import { computeBodyDiff, PM_SIZES, type MediaProfileOption } from './store';

export const PROMPTS_SHELL_HTML = `
  <div class="ms-pm2-head">
    <div>
      <h1 class="ms-pm2-title">提示词中心</h1>
      <p class="ms-pm2-sub">模板库 · 变量槽位 · 版本对比 · AI 助手与预览生成</p>
    </div>
    <div class="ms-pm2-head-actions">
      <button class="btn" type="button" data-pm-io>导入 / 导出 / 模板</button>
      <button class="btn btn-primary" type="button" data-pm-new>+ 新建提示词</button>
    </div>
  </div>

  <div class="ms-pm2-grid">
    <aside class="ms-pm2-col">
      <div class="ms-pm2-card">
        <input class="input" type="search" placeholder="搜索标题、正文、标签…" data-pm-search />
        <div class="chips" data-pm-filters>
          <button class="chip is-active" type="button" data-pm-filter="all">全部</button>
          <button class="chip" type="button" data-pm-filter="starred">★ 收藏</button>
          <button class="chip" type="button" data-pm-filter="image">图片</button>
          <button class="chip" type="button" data-pm-filter="video">视频</button>
        </div>
        <div class="ms-pm2-tags" data-pm-tags></div>
        <div class="ms-pm2-list" data-pm-list>
          <p class="action-hint">加载提示词中…</p>
        </div>
      </div>
    </aside>

    <section class="ms-pm2-col">
      <div class="ms-pm2-card">
        <div class="ms-pm2-card-head">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <h3 class="ms-pm2-card-title" data-pm-ed-heading>新建提示词</h3>
            <span class="badge" data-pm-origin hidden></span>
            <span class="ms-pm2-dirty" data-pm-dirty hidden>未保存</span>
          </div>
          <div style="display:flex;gap:6px;align-items:center">
            <button class="btn btn-sm" type="button" data-pm-ed-star hidden>☆ 收藏</button>
            <button class="btn btn-sm btn-primary" type="button" data-pm-save>保存</button>
            <button class="btn btn-sm" type="button" data-pm-delete hidden style="color:var(--crimson,#c9452c)">删除</button>
          </div>
        </div>

        <div class="ms-pm2-field">
          <label for="pm2-title">标题</label>
          <input id="pm2-title" class="input" type="text" placeholder="给提示词起一个易识别的名字" data-pm-f-title />
        </div>

        <div class="ms-pm2-field">
          <label for="pm2-body">
            <span>正文模板</span>
            <span class="action-hint">用 <code>{{变量名}}</code> 声明可填槽位</span>
          </label>
          <textarea id="pm2-body" class="input ms-pm2-textarea" rows="6" placeholder="描述画面主体、光影、构图与风格，例如：{{主体}}，电影感柔光…" data-pm-f-body></textarea>
        </div>

        <div class="ms-pm2-field">
          <label for="pm2-neg">负向提示词（可选）</label>
          <textarea id="pm2-neg" class="input ms-pm2-textarea is-sm" rows="2" placeholder="不想出现的元素，如：水印、模糊、畸变" data-pm-f-neg></textarea>
          <div class="ms-pm2-neg-hint" data-pm-neg-hint hidden></div>
        </div>

        <div class="ms-pm2-row2">
          <div class="ms-pm2-field">
            <label for="pm2-tags">标签（逗号或空格分隔）</label>
            <input id="pm2-tags" class="input" type="text" placeholder="封面, 极简, 暖色调" data-pm-f-tags />
          </div>
          <div class="ms-pm2-field">
            <label for="pm2-notes">备注</label>
            <input id="pm2-notes" class="input" type="text" placeholder="适用场景或调参说明" data-pm-f-notes />
          </div>
        </div>

        <div class="ms-pm2-row2">
          <div class="ms-pm2-field">
            <label for="pm2-size">默认画幅</label>
            <select id="pm2-size" class="input" data-pm-f-size>
              <option value="">（不指定画幅）</option>
              ${PM_SIZES.map((s) => `<option value="${s}">${s}</option>`).join('')}
            </select>
          </div>
          <div class="ms-pm2-field">
            <label for="pm2-profile">媒体档案</label>
            <select id="pm2-profile" class="input" data-pm-f-profile>
              <option value="">（不指定档案）</option>
            </select>
          </div>
        </div>
      </div>

      <div class="ms-pm2-card" data-pm-meta-card hidden>
        <div class="ms-pm2-tabs">
          <button class="chip is-active" type="button" data-pm-tab="versions">版本历史</button>
          <button class="chip" type="button" data-pm-tab="stats">使用统计</button>
        </div>
        <div data-pm-tab-body></div>
      </div>
    </section>

    <aside class="ms-pm2-col ms-pm2-right">
      <div class="ms-pm2-card" data-pm-use-card>
        <div class="ms-pm2-card-head">
          <h3 class="ms-pm2-card-title">使用与预览</h3>
          <span class="action-hint" data-pm-use-model></span>
        </div>
        <div class="ms-pm2-slot-list" data-pm-slots></div>
        <div class="ms-pm2-preview-box" data-pm-preview></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn btn-primary" type="button" data-pm-gen>生成预览</button>
          <button class="btn" type="button" data-pm-copy>复制提示词</button>
        </div>
        <div data-pm-mg-host hidden></div>
      </div>

      <div class="ms-pm2-card">
        <div class="ms-pm2-card-head">
          <h3 class="ms-pm2-card-title">AI 提示词助手</h3>
          <div class="chips">
            <button class="chip is-active" type="button" data-pm-cp-mode="compose">起草</button>
            <button class="chip" type="button" data-pm-cp-mode="refine">润色</button>
            <button class="chip is-active" type="button" data-pm-cp-lang="zh">中</button>
            <button class="chip" type="button" data-pm-cp-lang="en">EN</button>
          </div>
        </div>
        <textarea class="input ms-pm2-textarea is-sm" rows="3" placeholder="描述你想要的画面创意或主题…" data-pm-cp-input></textarea>
        <div style="display:flex;gap:8px">
          <button class="btn btn-primary" type="button" data-pm-cp-run>生成候选</button>
          <button class="btn" type="button" data-pm-cp-reroll hidden>换一批</button>
        </div>
        <div data-pm-cp-out></div>
      </div>
    </aside>
  </div>
`;

export function renderProfileOptionsHtml(
  profiles: MediaProfileOption[],
  defaultProfileId: string,
): string {
  return (
    '<option value="">（不指定档案）</option>' +
    profiles
      .map((p) => {
        const suffix = p.model ? ` · ${p.model}` : '';
        const def = p.id === defaultProfileId ? '（默认）' : '';
        return `<option value="${escHtml(p.id)}">${escHtml(p.label + suffix + def)}</option>`;
      })
      .join('')
  );
}

export function renderTagsHtml(
  tags: Array<{ tag: string; count: number }>,
  activeTag: string,
): string {
  if (!tags.length) return '';
  return tags
    .slice(0, 16)
    .map(
      ({ tag, count }) =>
        `<button class="chip${activeTag === tag ? ' is-active' : ''}" type="button" data-pm-tag="${escHtml(tag)}">#${escHtml(tag)} (${count})</button>`,
    )
    .join('');
}

export function renderListHtml(items: PromptListItem[], activeId: string): string {
  if (!items.length) {
    return `<div class="empty" style="padding:16px 8px">
      <div class="empty-title">暂无匹配的提示词</div>
      <div class="empty-text">点击右上角「+ 新建提示词」或载入预置模板。</div>
    </div>`;
  }
  return items
    .map((it) => {
      const slotCount = Array.isArray(it.slots)
        ? it.slots.length
        : it.slots && typeof it.slots === 'object'
          ? Object.keys(it.slots).length
          : 0;
      const previewed = it.stats?.previewed ?? 0;
      const adopted = it.stats?.adopted ?? 0;
      const isOn = it.id === activeId;
      return `<div class="ms-pm2-item${isOn ? ' is-active' : ''}" data-pm-id="${escHtml(it.id)}">
        <div class="ms-pm2-item-top">
          <span class="ms-pm2-item-title">${escHtml(it.title || '未命名提示词')}</span>
          <button class="ms-pm2-star-btn${it.starred ? ' is-on' : ''}" type="button" data-pm-star-id="${escHtml(it.id)}" aria-label="${it.starred ? '取消收藏' : '收藏'}">${it.starred ? '★' : '☆'}</button>
        </div>
        ${it.excerpt ? `<div class="ms-pm2-item-excerpt">${escHtml(it.excerpt)}</div>` : ''}
        <div class="ms-pm2-item-meta">
          <span class="badge">v${it.version ?? 1}</span>
          ${slotCount > 0 ? `<span>${slotCount} 槽位</span>` : ''}
          ${previewed || adopted ? `<span>预 ${previewed} · 采 ${adopted}</span>` : ''}
        </div>
      </div>`;
    })
    .join('');
}

export function renderMetaTabHtml(rec: PromptRecord, metaTab: 'versions' | 'stats'): string {
  if (metaTab === 'versions') {
    const vs = Array.isArray(rec.versions) ? rec.versions : [];
    if (!vs.length) return '<p class="action-hint">暂无版本记录</p>';
    const latestV = vs[vs.length - 1]?.v;
    const cards = [...vs]
      .reverse()
      .map((v, idxRev) => {
        const origIdx = vs.length - 1 - idxRev;
        const prev = origIdx > 0 ? vs[origIdx - 1] : null;
        const diffHtml = prev ? computeBodyDiff(prev.body, v.body, escHtml) : escHtml(v.body || '');
        const isCur = v.v === latestV;
        return `<div class="ms-pm2-ver-card">
          <div class="ms-pm2-ver-head">
            <div>
              <strong>v${v.v}</strong>
              ${v.message ? ` <span class="action-hint">· ${escHtml(v.message)}</span>` : ''}
              ${v.saved_at ? ` <span class="action-hint">· ${escHtml(String(v.saved_at).replace('T', ' ').slice(0, 16))}</span>` : ''}
            </div>
            ${isCur ? '<span class="badge pass">当前版本</span>' : `<button class="btn btn-sm" type="button" data-pm-restore="${v.v}">回滚到此版</button>`}
          </div>
          <pre class="ms-pm2-diff">${diffHtml}</pre>
        </div>`;
      })
      .join('');
    return `<div class="ms-pm2-ver-list">${cards}</div>`;
  }

  const st = rec.stats ?? {};
  const perVer = st.versions ?? {};
  const verRows = Object.entries(perVer)
    .sort(([a], [b]) => Number(b) - Number(a))
    .map(
      ([v, row]) =>
        `<div style="display:flex;justify-content:space-between;font-size:12px;padding:4px 0;border-bottom:1px solid var(--line,#e5e7eb)">
          <span>v${escHtml(v)}</span>
          <span>预览 ${row.previewed ?? 0} 次 · 采纳 ${row.adopted ?? 0} 次</span>
        </div>`,
    )
    .join('');
  return `
    <div style="display:flex;gap:16px;flex-wrap:wrap;font-size:13px">
      <div>累计预览：<strong>${st.previewed ?? 0}</strong> 次</div>
      <div>累计采纳：<strong>${st.adopted ?? 0}</strong> 次</div>
      <div>最近使用：<strong>${escHtml(st.last_used_at ? String(st.last_used_at).replace('T', ' ').slice(0, 16) : '尚未记录')}</strong></div>
    </div>
    ${verRows ? `<div style="margin-top:10px">${verRows}</div>` : '<p class="action-hint" style="margin-top:8px">暂无分版本统计</p>'}
  `;
}

export function renderSlotsHtml(
  slots: string[],
  slotDefs: Record<string, { label?: string; choices?: string[]; hint?: string }>,
  slotValues: Record<string, string>,
): string {
  if (!slots.length) {
    return '<p class="action-hint">当前模板无 <code>{{变量}}</code> 槽位，可直接复制或生成预览。</p>';
  }
  return slots
    .map((name) => {
      const def = slotDefs[name] ?? {};
      const val = slotValues[name] ?? '';
      const label = def.label || name;
      const ctrl =
        Array.isArray(def.choices) && def.choices.length
          ? `<select class="input" data-pm-slot-in="${escHtml(name)}">
              <option value="">请选择…</option>
              ${def.choices.map((c) => `<option value="${escHtml(c)}"${c === val ? ' selected' : ''}>${escHtml(c)}</option>`).join('')}
            </select>`
          : `<input class="input" type="text" data-pm-slot-in="${escHtml(name)}" value="${escHtml(val)}" placeholder="填写 ${escHtml(label)}" />`;
      return `<div class="ms-pm2-field">
        <label>${escHtml(label)}</label>
        ${ctrl}
        ${def.hint ? `<span class="action-hint">${escHtml(def.hint)}</span>` : ''}
      </div>`;
    })
    .join('');
}

export function renderCopilotOutHtml(
  candidates: PromptCopilotCandidate[],
  critique: string[],
): string {
  if (!candidates.length && !critique.length) return '';
  const critHtml = critique.length
    ? `<ul class="ms-pm2-critique">${critique.map((c) => `<li>${escHtml(c)}</li>`).join('')}</ul>`
    : '';
  const candsHtml = candidates
    .map(
      (c, i) => `<div class="ms-pm2-cand">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
          <strong>${escHtml(c.title || `候选 ${i + 1}`)}</strong>
          <button class="btn btn-sm" type="button" data-pm-cp-adopt="${i}">采纳到编辑器</button>
        </div>
        <div class="ms-pm2-cand-body">${escHtml(c.body || '')}</div>
        ${c.negative ? `<div class="action-hint">负向：${escHtml(c.negative)}</div>` : ''}
      </div>`,
    )
    .join('');
  return `${critHtml}<div class="ms-pm2-cand-list">${candsHtml}</div>`;
}
