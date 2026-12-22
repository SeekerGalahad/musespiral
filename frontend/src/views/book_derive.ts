/**
 * Tier C F3：衍生页签块（Doc 04 §4.4 衍生行、§4.5 #7、§4.6 C/D；后端 = C5 +
 * F3 后端数据面已落地面：GET /api/book/derive(+file) 与 8 + 1 个 POST）。
 *
 * 独立懒加载块：**点「衍生」页签才装载**（04 §2.3 装载序；book_desk 在 derive
 * 分支首次 `import('./book_derive')`，只装载一次）。本块只由 book_desk 挂载、
 * 不碰 location.hash、不调全局 toast、不在对话框宿主之外造浮层（04 §2.4）。
 *
 * 四个子面：分镜表（可改可存）/ 关键帧审片（确认 / 重抽 / 跳过 + 调用计数）/
 * 动态分镜 / 多声线有声书；对话框 #7「生成关键帧：先看计划」在本块渲染。
 *
 * 硬性点：空态「衍生物只从定稿章长出来」；stale 标注（章重开 → 衍生物过期）；
 * 重抽计数 +1 的呈现（`media.calls` 先计数后调用）；进度条走
 * `fiction.audiobook_progress` 事件（由 book_desk 订阅后转发到本 handle）。
 *
 * 纯函数正典在 book_storyboard.ts / book_audiobook.ts（frontend/tests/book_derive.test.ts
 * 锁行为）；DOM 行为不在 vitest（node 环境），由 04 §八走查覆盖。
 */

// 样式随块走（04 §2.3）：衍生块独立 CSS chunk，点「衍生」页签时才随块加载。
import './book_derive.css';
import { ApiError, getJSON, postJSON, waitForJob } from '../core/api';
import { el as elBase } from '../core/dom';
import {
  MAX_CALLS_DEFAULT,
  MAX_CALLS_HARD,
  animaticHeadline,
  animaticReady,
  applyShotEdits,
  callsCounterText,
  missingAssetLines,
  planHeadline,
  renderKeyframeReview,
  renderStoryboardTable,
  usedCalls,
  type AnimaticPlanView,
  type BoardView,
  type KeyframePlanView,
  type KeyframesCountView,
  type ShotEdit,
} from './book_storyboard';
import {
  renderAttribution,
  renderCastTable,
  renderProgress,
  pendingLineCount,
  type AudiobookView,
  type CastRowView,
  type ScriptRowView,
} from './book_audiobook';

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 服务端视图形状（derive_actions.derive_payload） ──────

export interface DeriveNodeView {
  node_id: string;
  title: string;
  status: string;
  locked: boolean;
  derive?: {
    storyboard?: { exists?: boolean; shots?: number; stale?: boolean; board?: BoardView | null };
    keyframes?: KeyframesCountView;
  };
}

export interface DerivePayload {
  ok: boolean;
  slug: string;
  nodes: DeriveNodeView[];
  audiobook: AudiobookView;
  disclosure: string;
}

export interface DeriveMountOpts {
  host: HTMLElement;
  dialog: HTMLElement;
  slug: string;
  nodeId: string;
  locked: boolean;
  msg: (text: string, kind?: 'info' | 'ok' | 'err', action?: { label: string; run: () => void }) => void;
}

export interface BookDeriveHandle {
  /** 换宿主（book_desk 每次 paintPanel 都重建 tabpanel body；块只装载一次，宿主重绑）。 */
  attach(host: HTMLElement): void;
  setContext(nodeId: string, locked: boolean): void;
  refresh(): Promise<void>;
  keyframeReady(p: Record<string, unknown>): void;
  audiobookProgress(p: Record<string, unknown>): void;
  /** 待审关键帧数（供 book_desk 在未装载时更新页签角标）。 */
  pendingFrames(): number;
  destroy(): void;
}

export const DERIVE_EMPTY_TEXT = '衍生物只从定稿章长出来';

const M4B_FALLBACK_DISCLOSURE = '语音来自 edge-tts（非官方接口）；稳定性与商用授权不由本项目保证。';

// ── 对话框基座（#7 计划对话框 + 三个确认框；安全项默认焦点） ──

function dlgBackdrop(dialogHost: HTMLElement, title: string): { dlg: HTMLDivElement; close: () => void } {
  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: 'bk-dlg',
    role: 'dialog',
    'aria-modal': 'true',
    'aria-labelledby': 'bk-dlg-title',
  });
  dlg.appendChild(el('h2', { id: 'bk-dlg-title' }, title));
  backdrop.appendChild(dlg);
  dialogHost.innerHTML = '';
  dialogHost.appendChild(backdrop);
  const prevFocus = document.activeElement as HTMLElement | null;
  const close = (): void => {
    backdrop.remove();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  backdrop.addEventListener('keydown', (ev) => {
    const kev = ev as KeyboardEvent;
    if (kev.key === 'Escape') {
      kev.preventDefault();
      close();
    } else if (kev.key === 'Tab') {
      const f = Array.from(dlg.querySelectorAll('button,input,select,textarea,[href]')).filter(
        (x) => !(x as HTMLButtonElement).disabled && (x as HTMLElement).offsetParent !== null,
      ) as HTMLElement[];
      if (!f.length) return;
      const i = f.indexOf(document.activeElement as HTMLElement);
      if (kev.shiftKey && i <= 0) {
        kev.preventDefault();
        f[f.length - 1].focus();
      } else if (!kev.shiftKey && (i < 0 || i === f.length - 1)) {
        kev.preventDefault();
        f[0].focus();
      }
    }
  });
  return { dlg, close };
}

interface ConfirmOpts {
  title: string;
  lines: string[];
  note: string;
  confirmLabel: string;
  blocked?: string;
  extra?: (dlg: HTMLElement) => void;
  onConfirm: () => void;
}

function openConfirmDialog(dialogHost: HTMLElement, o: ConfirmOpts): void {
  const { dlg, close } = dlgBackdrop(dialogHost, o.title);
  for (const line of o.lines) {
    if (line) dlg.appendChild(el('p', {}, line));
  }
  dlg.appendChild(el('p', { className: 'bk-der-note' }, o.note));
  o.extra?.(dlg);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, o.confirmLabel);
  if (o.blocked) {
    ok.disabled = true;
    ok.title = o.blocked;
  }
  cancel.addEventListener('click', close);
  ok.addEventListener('click', () => {
    close();
    o.onConfirm();
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus(); // 默认焦点 = 安全项（04 §4.5 共同规则）
}

// ── 挂载 ────────────────────────────────────────────────

export async function mountBookDerive(opts: DeriveMountOpts): Promise<BookDeriveHandle> {
  let host = opts.host;
  const { dialog, slug, msg } = opts;
  let nodeId = opts.nodeId;
  let locked = opts.locked;
  let state: 'loading' | 'ok' | 'err' = 'loading';
  let err = '';
  let payload: DerivePayload | null = null;
  let busy = false;
  let animaticOut = '';
  let liveProgress: { done: number; total: number } | null = null;
  let destroyed = false;
  let seq = 0;

  function describeError(e: unknown): string {
    if (e instanceof ApiError) {
      if (e.status === 409) return `同类任务已在跑，稍后再试（${e.message}）`;
      if (e.status === 404) return '书或节点不存在（可能已被移动或删除）';
      if (e.status === 400 && /confirm/i.test(e.message)) {
        return '操作没有被服务器接受（缺少确认标记）';
      }
      return e.message;
    }
    return e instanceof Error ? e.message : '未知错误';
  }

  function node(): DeriveNodeView | null {
    if (!payload) return null;
    return payload.nodes.find((n) => n.node_id === nodeId) || null;
  }

  function board(): BoardView | null {
    return (node()?.derive?.storyboard?.board as BoardView | null) || null;
  }

  function stale(): boolean {
    return !!node()?.derive?.storyboard?.stale;
  }

  function audiobook(): AudiobookView {
    return payload?.audiobook || { cast: [], script: [], progress: {}, output: '' };
  }

  // ── 渲染 ──

  function section(title: string, actionNodes: HTMLElement[], bodyClass = 'bk-der-body'): { sec: HTMLElement; body: HTMLElement } {
    const sec = el('section', { className: 'bk-der-sec' });
    const head = el('div', { className: 'bk-der-head' });
    head.appendChild(el('h3', {}, title));
    const acts = el('div', { className: 'bk-der-acts' });
    for (const a of actionNodes) acts.appendChild(a);
    head.appendChild(acts);
    sec.appendChild(head);
    const body = el('div', { className: bodyClass });
    sec.appendChild(body);
    return { sec, body };
  }

  function btn(label: string, act: () => void, opts2: { disabled?: boolean; title?: string; cls?: string } = {}): HTMLElement {
    const b = el('button', { className: opts2.cls || 'btn btn-sm', type: 'button' }, label);
    b.disabled = !!opts2.disabled || busy;
    if (opts2.title) b.title = opts2.title;
    b.addEventListener('click', act);
    return b;
  }

  function paint(): void {
    if (destroyed) return;
    host.innerHTML = '';
    if (state === 'loading') {
      const sec = el('section', { className: 'bk-der-sec' });
      const body = el('div', { className: 'bk-der-body' });
      for (let i = 0; i < 4; i += 1) body.appendChild(el('div', { className: 'skel-line w70', 'aria-hidden': 'true' }));
      sec.appendChild(body);
      const p = el('div', { className: 'bk-derive' });
      p.appendChild(sec);
      host.appendChild(p);
      return;
    }
    if (state === 'err') {
      const wrap = el('div', { className: 'bk-derive' });
      const row = el('p', { className: 'bk-der-note' }, `衍生物读取失败：${err || '未知错误'}`);
      row.appendChild(btn('重试', () => void refresh(), { cls: 'btn btn-sm' }));
      wrap.appendChild(row);
      host.appendChild(wrap);
      return;
    }
    const wrap = el('div', { className: 'bk-derive' });
    const current = node();
    const b = board();

    if (!current) {
      wrap.appendChild(el('p', { className: 'bk-der-note' }, '这一章还没有衍生物入口。'));
    } else if (!locked && !b) {
      // 硬性点：未定稿空态
      const sec = el('section', { className: 'bk-der-sec' });
      const empty = el('div', { className: 'bk-empty bk-der-body' });
      empty.appendChild(el('h2', {}, DERIVE_EMPTY_TEXT));
      empty.appendChild(
        el('p', {}, '定稿之后才能拆镜、出关键帧。重开一章，它的衍生物会标为过期，但不会自动重做，因为出图要花钱。'),
      );
      sec.appendChild(empty);
      wrap.appendChild(sec);
      host.appendChild(wrap);
      return;
    } else {
      // 分镜表
      const buildBtn = btn(b ? '重新拆镜' : '拆镜', () => void doBuild(), {
        title: '用纯文本模型把定稿章拆成镜头（零图像费用）',
      });
      const renderBtn = btn('生成关键帧', () => void openKeyframePlan(), {
        disabled: !b || !(b.shots || []).length,
        title: b ? '先看计划（零费用），确认后才出图' : '先「拆镜」',
      });
      const { sec: sbSec, body: sbBody } = section('分镜表', [buildBtn, renderBtn]);
      if (stale()) {
        // B1-S4：顶部显性披露条 + 手动引导按钮（零自动计费任务——重开绝不静默触发）。
        // 拆镜只吃定稿章（storyboard_service.build_storyboard_now 校验 locked），故未定稿时
        // 按钮置灰并说明原因，不给一个必然 400 的动作。
        const bar = el('div', { className: 'bk-der-stale bk-der-stale-top', role: 'status' });
        const grow = el('div', { className: 'bk-der-stale-grow' });
        grow.appendChild(el('strong', {}, '这一章重开过：已有衍生物已标为过期'));
        grow.appendChild(
          el('span', { className: 'bk-der-stale-sub' },
            locked
              ? '重跑不会自动发生（拆镜与出图都计费）。可以现在「仅重刷本节分镜」重读当前正文，或重开→改正文→再定稿。'
              : '重跑不会自动发生（拆镜与出图都计费）。拆镜只吃定稿章：先改完正文→再定稿，之后可「仅重刷本节分镜」。'),
        );
        bar.appendChild(grow);
        const rerun = btn('仅重刷本节分镜', () => void doBuild(), {
          disabled: !locked,
          cls: 'btn btn-sm',
          title: locked
            ? '只重跑这一节的拆镜（纯文本模型，零图像费用）；不自动生成关键帧'
            : '当前章在修改中：拆镜只吃定稿章，先定稿再回来重刷（本按钮零费用，不会出图）',
        });
        bar.appendChild(rerun);
        sbSec.appendChild(bar);
      }
      if (b) {
        renderStoryboardTable(sbBody, { board: b, nodeId, slug }, { onSave: (edits) => void doSaveBoard(edits) });
      } else {
        sbBody.appendChild(el('p', { className: 'bk-der-note' }, '还没有分镜表。点「拆镜」让模型读一遍定稿章，产出镜头表（纯文本，不出图）。'));
      }
      wrap.appendChild(sbSec);

      // 关键帧审片
      const used = usedCalls(b);
      const reviewBtn = btn('生成关键帧', () => void openKeyframePlan(), {
        disabled: !b || !(b.shots || []).length,
      });
      const { sec: kfSec, body: kfBody } = section('关键帧审片', [reviewBtn]);
      kfBody.appendChild(el('p', { className: 'bk-der-note' }, callsCounterText(used, MAX_CALLS_DEFAULT)));
      if (b) {
        renderKeyframeReview(
          kfBody,
          { board: b, slug, nodeId, used, max: MAX_CALLS_DEFAULT },
          { onApprove: (shotId, action) => void doApprove(shotId, action) },
        );
      } else {
        kfBody.appendChild(el('p', { className: 'bk-der-note' }, '还没有镜头可审。'));
      }
      wrap.appendChild(kfSec);

      // 动态分镜
      const animBtn = btn('合成动态分镜', () => void openAnimaticPlan(), {
        disabled: !animaticReady(b),
        title: animaticReady(b) ? '先看计划（零费用），确认后合成' : '至少一镜确认后才能合成',
      });
      const { sec: anSec, body: anBody } = section('动态分镜', [animBtn]);
      anBody.appendChild(
        el('p', { className: 'bk-der-note' }, '输入 = 按序的已确认关键帧 + 每镜时长（有台词则用配音实长）。未确认的镜不进预览。'),
      );
      if (animaticOut) anBody.appendChild(el('p', { className: 'bk-der-out' }, `产物：${animaticOut}`));
      wrap.appendChild(anSec);

      // 有声书
      const ab = audiobook();
      const pending = pendingLineCount(ab.script);
      const speakersBtn = btn('归属台词', () => void openSpeakersDialog(), {
        disabled: !locked,
        title: locked ? '确定性层先跑，未知行再送模型' : '只有定稿章可以做台词归属',
      });
      const renderAbBtn = btn('合成有声书', () => void openAudiobookRenderDialog(), {
        title: '按行合成（行级缓存）；先给每个角色选音色更稳',
      });
      const { sec: abSec, body: abBody } = section('有声书', [speakersBtn, renderAbBtn]);
      if (!(ab.cast || []).length) {
        abBody.appendChild(el('p', { className: 'bk-der-note' }, '已为叙述者与脚本角色预填默认音色，可直接调整后点击「保存音色表」。'));
      }
      renderCastTable(abBody, { cast: (ab.cast || []) as CastRowView[], script: (ab.script || []) as ScriptRowView[] }, { onSave: (cast) => void doSaveCast(cast) });
      renderProgress(abBody, {
        progress: ab.progress,
        output: ab.output,
        disclosure: payload?.disclosure || M4B_FALLBACK_DISCLOSURE,
        live: liveProgress,
        running: busy,
      });
      renderAttribution(
        abBody,
        { script: (ab.script || []) as ScriptRowView[], cast: (ab.cast || []) as CastRowView[], pending },
        { onAssign: (lines) => void doAssign(lines) },
      );
      // 缺音色提示已在 cast 区顶端；合成入口在 section 头。
      wrap.appendChild(abSec);
    }

    host.appendChild(wrap);
  }

  // ── 动作 ──

  async function refresh(): Promise<void> {
    if (destroyed) return;
    const my = ++seq;
    if (!payload) {
      state = 'loading';
      paint();
    }
    try {
      const data = await getJSON<DerivePayload>(`/api/book/derive?slug=${encodeURIComponent(slug)}`);
      if (destroyed || my !== seq) return;
      payload = data;
      state = 'ok';
      err = '';
    } catch (e) {
      if (destroyed || my !== seq) return;
      state = 'err';
      err = describeError(e);
    }
    paint();
  }

  function afterJob(job: Record<string, unknown>, doneText: string): void {
    if (job.status === 'failed') {
      msg(`${doneText}失败：${String(job.error || '未知原因')}`, 'err');
    }
  }

  async function doBuild(): Promise<void> {
    if (busy) return;
    busy = true;
    paint();
    try {
      const r = await postJSON<{ job_id: string }>('/api/book/storyboard/build', {
        confirm: true,
        slug,
        node_id: nodeId,
      });
      msg('拆镜中：读一遍定稿章（纯文本模型，不出图）', 'info');
      const job = await waitForJob(String(r.job_id));
      if (job.status !== 'failed') {
        const n = Number(((job.result || {}) as { shots?: number }).shots) || 0;
        msg(`拆镜完成：${n} 镜`, 'ok');
      } else {
        afterJob(job, '拆镜');
      }
    } catch (e) {
      msg(`拆镜失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function doSaveBoard(edits: Record<string, ShotEdit>): Promise<void> {
    const b = board();
    if (!b || busy) return;
    busy = true;
    try {
      const r = await postJSON<{ shots?: number; warnings?: string[] }>('/api/book/storyboard/save', {
        confirm: true,
        slug,
        node_id: nodeId,
        board: applyShotEdits(b, edits),
      });
      const w = (r.warnings || []).length;
      msg(w ? `分镜表已保存（${w} 条提醒）` : `分镜表已保存（${Number(r.shots) || 0} 镜）`, 'ok');
    } catch (e) {
      msg(`保存失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function openKeyframePlan(): Promise<void> {
    if (busy) return;
    busy = true;
    paint();
    try {
      const plan = await postJSON<KeyframePlanView>('/api/book/storyboard/render', {
        confirm: true, // 全站动作面统一 confirm 闸门（即便 dry_run 零费用）
        dry_run: true,
        slug,
        node_id: nodeId,
      });
      if (destroyed) return;
      const missing = missingAssetLines(plan);
      const calls = Number(plan.calls) || 0;
      const overHard = calls > MAX_CALLS_HARD;
      const noReady = calls === 0 && missing.length > 0;
      let maxInput: HTMLInputElement | null = null;
      openConfirmDialog(dialog, {
        title: '生成关键帧：先看计划',
        lines: [
          planHeadline(plan),
          missing.length ? `缺参考图的镜头（先不出）：${missing.join('；')}` : '参考图齐备：所有镜头都有可用参考图',
          noReady ? '操作引导：请先切到「设定」页签，选中对应地点/角色卡点「生成场景母图」或「生成立绘」，绑定参考图后再生成关键帧。' : '',
          overHard ? `计划调用数 ${plan.calls} > 硬上限 ${MAX_CALLS_HARD}` : '',
        ],
        note: '还没有发任何请求，确认后才会出图。缺参考图的镜「先不出」。',
        confirmLabel: noReady ? '缺少参考图（0 次可生成）' : `确认，生成 ${calls} 次`,
        blocked: overHard
          ? `计划调用数超过硬上限 ${MAX_CALLS_HARD}，先拆镜再生成`
          : noReady
            ? '所有镜头均缺少参考图，请先在「设定」页签生成场景母图或角色立绘'
            : undefined,
        extra: (dlg) => {
          const row = el('div', { className: 'bk-der-acts' });
          row.appendChild(el('label', {}, '调用上限'));
          maxInput = el('input', { type: 'number', min: '1', max: String(MAX_CALLS_HARD), value: String(Math.max(MAX_CALLS_DEFAULT, Math.min(MAX_CALLS_HARD, Number(plan.calls) || 0))) });
          row.appendChild(maxInput);
          row.appendChild(el('span', { className: 'bk-der-count' }, `默认 ${MAX_CALLS_DEFAULT}，硬上限 ${MAX_CALLS_HARD}`));
          dlg.appendChild(row);
        },
        onConfirm: () => {
          const mc = Number(maxInput?.value) || MAX_CALLS_DEFAULT;
          void doRender(mc);
        },
      });
    } catch (e) {
      if (!destroyed) msg(`计划失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      paint();
    }
  }

  async function doRender(maxCalls: number): Promise<void> {
    if (busy) return;
    busy = true;
    paint();
    try {
      const r = await postJSON<{ job_id: string }>('/api/book/storyboard/render', {
        dry_run: false,
        confirm: true,
        slug,
        node_id: nodeId,
        max_calls: maxCalls,
      });
      msg('关键帧生成中：逐镜出现待审缩略图', 'info');
      const job = await waitForJob(String(r.job_id));
      if (job.status !== 'failed') {
        const n = Number(((job.result || {}) as { calls?: number }).calls) || 0;
        msg(`关键帧生成完成：用 ${n} 次调用`, 'ok');
      } else {
        afterJob(job, '关键帧生成');
      }
    } catch (e) {
      msg(`生成失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function doApprove(shotId: string, action: 'approve' | 'skip' | 'rescan'): Promise<void> {
    if (busy) return;
    busy = true;
    paint();
    try {
      const r = await postJSON<{ status?: string; job_id?: string }>('/api/book/storyboard/approve', {
        confirm: true,
        slug,
        node_id: nodeId,
        shot_id: shotId,
        action,
      });
      if (action === 'rescan' && r.job_id) {
        msg(`重抽 ${shotId}：本次 +1 计数（计费，无自动重试）`, 'info');
        const job = await waitForJob(String(r.job_id));
        if (job.status === 'failed') afterJob(job, `重抽 ${shotId}`);
        else msg(`重抽完成：${shotId} 回到待审`, 'ok');
      } else {
        msg(action === 'approve' ? `已确认 ${shotId}（已拷入 assets/）` : `已跳过 ${shotId}`, 'ok');
      }
    } catch (e) {
      msg(`操作失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function openAnimaticPlan(): Promise<void> {
    if (busy) return;
    busy = true;
    paint();
    try {
      const plan = await postJSON<AnimaticPlanView>('/api/book/storyboard/animatic', {
        confirm: true, // 全站动作面统一 confirm 闸门（即便 dry_run 零费用）
        dry_run: true,
        slug,
        node_id: nodeId,
      });
      if (destroyed) return;
      openConfirmDialog(dialog, {
        title: '合成动态分镜：先看计划',
        lines: [animaticHeadline(plan), (plan.unconfirmed || []).map((u) => `${u.shot_id}（${u.status}）先不入`).join('、')],
        note: '还没有发任何请求，确认后才合成。复用行级配音缓存的部分零额外合成。',
        confirmLabel: '确认，合成',
        blocked: !plan.shots.length ? '没有可入预览的已确认帧' : undefined,
        onConfirm: () => void doAnimatic(),
      });
    } catch (e) {
      if (!destroyed) msg(`计划失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      paint();
    }
  }

  async function doAnimatic(): Promise<void> {
    if (busy) return;
    busy = true;
    paint();
    try {
      const r = await postJSON<{ job_id: string }>('/api/book/storyboard/animatic', {
        confirm: true,
        slug,
        node_id: nodeId,
      });
      msg('动态分镜合成中', 'info');
      const job = await waitForJob(String(r.job_id));
      if (job.status !== 'failed') {
        const out = String(((job.result || {}) as { output?: string }).output || '');
        if (out) animaticOut = out;
        msg(out ? `动态分镜完成：${out}` : '动态分镜完成', 'ok');
      } else {
        afterJob(job, '动态分镜合成');
      }
    } catch (e) {
      msg(`合成失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function openSpeakersDialog(): Promise<void> {
    const pending = pendingLineCount(audiobook().script);
    openConfirmDialog(dialog, {
      title: '归属台词',
      lines: [
        pending
          ? `当前有 ${pending} 行待指认（unknown 或低置信）`
          : '还没有脚本：第一遍会先跑确定性层（零调用）',
      ],
      note: '确定性层先跑（规则只能覆盖三成左右，约七成行要送模型）；人工指认过的行重跑永不被覆盖。',
      confirmLabel: '确认，归属台词',
      onConfirm: () => void doSpeakers(),
    });
  }

  async function doSpeakers(): Promise<void> {
    if (busy) return;
    busy = true;
    paint();
    try {
      const r = await postJSON<{ job_id: string }>('/api/book/audiobook/speakers', {
        confirm: true,
        slug,
        node_id: nodeId,
      });
      msg('台词归属中：确定性层 + 模型层', 'info');
      const job = await waitForJob(String(r.job_id));
      if (job.status !== 'failed') msg('台词归属完成', 'ok');
      else afterJob(job, '台词归属');
    } catch (e) {
      msg(`归属失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function doAssign(lines: Array<{ line_id: string; speaker: string }>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      const r = await postJSON<{ updated?: string[]; rejected?: string[] }>('/api/book/audiobook/script/save', {
        confirm: true,
        slug,
        lines,
      });
      const rej = (r.rejected || []).length;
      msg(rej ? `指认已保存（${rej} 行被拒）` : `指认已保存（${(r.updated || []).length} 行）`, 'ok');
    } catch (e) {
      msg(`保存指认失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function doSaveCast(cast: Record<string, { voice: string; rate: string; pitch: string }>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      await postJSON('/api/book/audiobook/cast', { confirm: true, slug, cast });
      msg('音色表已保存', 'ok');
    } catch (e) {
      msg(`保存音色表失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      await refresh();
    }
  }

  async function openAudiobookRenderDialog(): Promise<void> {
    openConfirmDialog(dialog, {
      title: '合成有声书',
      lines: [],
      note: '按行合成 → 拼章 → 封装 M4B。行级缓存：改一句台词只重合成那一行；限流时任务暂停而不是失败。',
      confirmLabel: '确认，合成有声书',
      onConfirm: () => void doAudiobookRender(),
    });
  }

  async function doAudiobookRender(): Promise<void> {
    if (busy) return;
    busy = true;
    liveProgress = null;
    paint();
    try {
      const r = await postJSON<{ job_id: string }>('/api/book/audiobook/render', { confirm: true, slug });
      msg('有声书合成中', 'info');
      const job = await waitForJob(String(r.job_id));
      if (job.status !== 'failed') {
        const out = String(((job.result || {}) as { output?: string }).output || '');
        msg(out ? `有声书完成：${out}` : '有声书完成', 'ok');
      } else {
        afterJob(job, '有声书合成');
      }
    } catch (e) {
      msg(`合成失败：${describeError(e)}`, 'err');
    } finally {
      busy = false;
      liveProgress = null;
      await refresh();
    }
  }

  // ── handle ──

  const handle: BookDeriveHandle = {
    attach(nextHost: HTMLElement) {
      host = nextHost;
    },
    setContext(nextNode: string, nextLocked: boolean) {
      nodeId = nextNode;
      locked = nextLocked;
    },
    refresh,
    keyframeReady() {
      void refresh();
    },
    audiobookProgress(p: Record<string, unknown>) {
      const done = Number(p.done) || 0;
      const total = Number(p.total) || 0;
      liveProgress = { done, total };
      paint();
    },
    pendingFrames() {
      return Number(node()?.derive?.keyframes?.pending_review) || 0;
    },
    destroy() {
      destroyed = true;
      host.innerHTML = '';
      dialog.innerHTML = '';
    },
  };

  await refresh();
  return handle;
}
