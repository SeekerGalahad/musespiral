/**
 * B3-S4 `#insight` 选题雷达行「🧺 入篮」增强（正典=WaveB3 设计 2026-12-07 §3.5.3-5 末段）。
 *
 * 为什么独立成块：`feedback_panel.ts` 背导入表单 + 聚类卡 + 入篮/启动会话编排（守单文件
 * ≤400 行硬红线，总览 §四.2）。本块只管雷达行的**无侵入装饰**——不改 `views/insight.js`
 * 的 `renderRadar()`（它每次重渲染都会清空 `#radar-body`），改由 `MutationObserver` 跟随补按钮。
 *
 * 幂等三重：`row.dataset.trayWired === '1'`（行级）、模块级单例 `radarObserver`（观察器级）、
 * `main.ts` 每进 `#insight` 调一次也只装饰「还没被装饰过的行」。
 *
 * 标题取雷达行的 `[data-t]`（`views/insight.js::rr()` 的标题 span 或 `<a>`）；
 * 若标题是 `<a href="#material?m=<mid>">`，顺带把素材 id 塞进 `ref.materialId`。
 */
import { showToast } from '../core/dom';
import { stagingTray, type TrayAddInput } from '../core/staging_tray';

export const RADAR_TITLE_MAX = 80;

/** 雷达行 → 创作篮条目（标题空 → null，不往篮里塞无名条目）。 */
export function buildRadarTrayInput(title: string, href = ''): TrayAddInput | null {
  const clean = String(title ?? '').trim().slice(0, RADAR_TITLE_MAX);
  if (!clean) return null;
  const m = /[?&]m=([0-9a-z]+)/i.exec(String(href ?? ''));
  return {
    id: `radar:${clean}`,
    kind: 'material',
    title: clean,
    subtitle: '选题雷达 · 候选选题',
    ref: m ? { materialId: m[1], source: 'topic_radar' } : { source: 'topic_radar' },
  };
}

let radarObserver: MutationObserver | null = null;

/** 幂等装饰：每个 `.radar-row` 只绑一次（`dataset.trayWired`），按钮带 `data-fb-radar`。 */
export function decorateRadarRows(root: ParentNode = document): number {
  if (!root || typeof root.querySelectorAll !== 'function') return 0;
  let wired = 0;
  for (const row of Array.from(root.querySelectorAll<HTMLElement>('.radar-row'))) {
    if (row.dataset.trayWired === '1') continue;
    const anchor = row.querySelector<HTMLElement>('[data-t]');
    const title = (anchor?.textContent ?? '').trim();
    if (!title) continue;
    row.dataset.trayWired = '1';
    const href = anchor instanceof HTMLAnchorElement ? anchor.getAttribute('href') ?? '' : '';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-ghost fb-tray-btn';
    btn.setAttribute('data-fb-radar', '1');
    btn.textContent = '🧺 入篮';
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const input = buildRadarTrayInput(title, href);
      if (!input) return showToast('该候选缺少标题，未入篮', 'err');
      const res = stagingTray.add(input);
      if (res.truncated) showToast('创作篮已满（最多 50 条），最旧一条已移出', 'info');
      else showToast(res.replaced ? '创作篮里已有该选题，已刷新条目' : '选题已加入创作篮', 'ok');
    });
    // 直接挂行末（雷达行以 <em>/<span> 收尾，挂到行本身最不容易被内联样式挤坏）
    row.appendChild(btn);
    wired += 1;
  }
  return wired;
}

/**
 * `#insight` 增强入口（`main.ts` 在 `view === 'insight'` 时调用）：
 * 立即装饰一次 + 挂 `#radar-body` 的 MutationObserver（雷达每次重渲染后自动补按钮）。
 */
export function enhanceInsightRadar(): number {
  if (typeof document === 'undefined') return 0;
  // 视图容器是 `#view-insight`（`views_registry` 的 sectionId）；`#insight` 只是 hash 名。
  const body = document.querySelector<HTMLElement>('#view-insight #radar-body')
    ?? document.querySelector<HTMLElement>('#radar-body');
  if (!body) return 0;
  const wired = decorateRadarRows(body);
  const MO = (globalThis as { MutationObserver?: typeof MutationObserver }).MutationObserver;
  if (typeof MO === 'function' && !radarObserver) {
    radarObserver = new MO(() => { decorateRadarRows(body); });
    radarObserver.observe(body, { childList: true, subtree: false });
  }
  return wired;
}

/** 测试/销毁用：断开观察器。 */
export function stopInsightRadarObserver(): void {
  radarObserver?.disconnect();
  radarObserver = null;
}
