/*! Per-Hunk Diff 审校面板（A3.1；脱离 #viewer，挂入 #wb-pane-diff，独立撤销栈，破 16k 墙）。 */
(function () {
'use strict';
var A = window.__mdpubArtApply = window.__mdpubArtApply || {};
var SUF = { annotated: '.annotated.md', quality_fix: '.quality_fix.md' };
var SRC = { annotated: '批注改写', quality_fix: '质量环修复', editorial: '编审建议', draft: '本地草稿恢复' };

var S = {
  gen: 0,
  open: false,
  path: '',
  source: '',
  annotCount: 0,
  baseText: '',
  newText: '',
  baseSha256: '',
  hunks: [],
  undoStack: [],
  redoStack: [],
  stale: false,
  internalWrite: false
};
A._session = S;

// ── A3.2 3 栏工作台控制器（ms.article.wb.v1；与 Diff 面板同属按需共享模块）──
var WB_KEY = 'ms.article.wb.v1';
var WB_RIGHT = ['preview', 'checks', 'diff', 'review', 'variants', 'versions', 'editorial', 'multimodal', 'actions'];
var WB = A._wb = {
  leftOpen: true, rightOpen: true, leftTab: 'outline', rightTab: 'preview',
  leftWidth: 240, rightWidth: 420, pvMode: 'live', _preFocus: null, ot: 0, mt: 0, bound: false
};
try {
  var _wd = JSON.parse(localStorage.getItem(WB_KEY) || '');
  if (_wd && typeof _wd === 'object') {
    if (typeof _wd.leftOpen === 'boolean') WB.leftOpen = _wd.leftOpen;
    if (typeof _wd.rightOpen === 'boolean') WB.rightOpen = _wd.rightOpen;
    if (_wd.leftTab === 'outline' || _wd.leftTab === 'materials') WB.leftTab = _wd.leftTab;
    if (WB_RIGHT.indexOf(_wd.rightTab) >= 0) WB.rightTab = _wd.rightTab;
    if (_wd.leftWidth >= 180 && _wd.leftWidth <= 360) WB.leftWidth = _wd.leftWidth;
    if (_wd.rightWidth >= 320 && _wd.rightWidth <= 680) WB.rightWidth = _wd.rightWidth;
  }
} catch (e) {}

function wbSave() {
  try {
    localStorage.setItem(WB_KEY, JSON.stringify({
      leftOpen: WB.leftOpen, rightOpen: WB.rightOpen, leftTab: WB.leftTab,
      rightTab: WB.rightTab, leftWidth: WB.leftWidth, rightWidth: WB.rightWidth
    }));
  } catch (e) {}
}

function wbApplyLayout() {
  var grid = g('wb-grid');
  if (!grid) return;
  grid.style.setProperty('--wb-l', WB.leftWidth + 'px');
  grid.style.setProperty('--wb-r', WB.rightWidth + 'px');
  grid.setAttribute('data-left-closed', WB.leftOpen ? '0' : '1');
  grid.setAttribute('data-right-closed', WB.rightOpen ? '0' : '1');
  var tl = g('wb-toggle-left'), tr = g('wb-toggle-right');
  if (tl) tl.setAttribute('aria-pressed', WB.leftOpen ? 'true' : 'false');
  if (tr) tr.setAttribute('aria-pressed', WB.rightOpen ? 'true' : 'false');
  wbSave();
}

function wbSetLeftTab(t) {
  WB.leftTab = t === 'materials' ? 'materials' : 'outline';
  document.querySelectorAll('[data-wb-left]').forEach(function (el) {
    var on = el.getAttribute('data-wb-left') === WB.leftTab;
    el.classList.toggle('is-active', on);
    el.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  if (g('wb-left-outline')) g('wb-left-outline').hidden = WB.leftTab !== 'outline';
  if (g('wb-left-materials')) g('wb-left-materials').hidden = WB.leftTab !== 'materials';
  wbSave();
}

function wbRenderOutline() {
  var host = g('wb-left-outline'), ea = g('edit-area');
  if (!host || !ea) return;
  var ls = String(ea.value || '').replace(/\r/g, '').split('\n'), out = [], inCode = false, i, m;
  for (i = 0; i < ls.length; i++) {
    if (/^\x60{3}/.test(ls[i])) { inCode = !inCode; continue; }
    if (!inCode && (m = ls[i].match(/^(#{1,4})\s+(.+)$/))) {
      out.push('<button type="button" class="wb-ol-item wb-ol-' + m[1].length + '" data-wb-line="' + i + '" title="' + esc(m[2].trim()) + '">' + esc(m[2].trim()) + '</button>');
    }
  }
  host.innerHTML = out.length ? out.join('') : '<p class="action-hint">暂无标题</p>';
}
A.wbOutline = wbRenderOutline;

function wbSetPvMode(m) {
  WB.pvMode = m === 'render' ? 'render' : 'live';
  document.querySelectorAll('[data-pv-mode]').forEach(function (b) {
    b.classList.toggle('is-active', b.getAttribute('data-pv-mode') === WB.pvMode);
  });
  var lv = g('wb-pv-live'), st = g('preview-stage'), em = g('preview-empty');
  if (WB.pvMode === 'live') {
    if (lv) lv.hidden = false;
    if (st) st.hidden = true;
    if (em) em.hidden = true;
    if (typeof renderLive === 'function') renderLive();
  } else {
    if (lv) lv.hidden = true;
    if (typeof mountPreview === 'function') mountPreview();
  }
}

function wbSearchMaterials(q) {
  var list = g('wb-mat-list');
  if (!list) return;
  q = String(q || '').trim();
  if (!q) { list.innerHTML = '<p class="action-hint">输入关键词快速插入素材引用。</p>'; return; }
  getJSON('/api/materials?q=' + encodeURIComponent(q) + '&limit=12').then(function (d) {
    var rows = (d && d.items) || [];
    list.innerHTML = rows.length ? rows.map(function (m) {
      var mid = String(m.material_id || m.id || '').trim();
      var t = String(m.title || mid || '素材');
      return '<div class="wb-mat-row"><span title="' + esc(t) + '">' + esc(t) + '</span><button class="btn dh-btn" type="button" data-wb-ins="' + esc(t) + '" data-wb-ins-id="' + esc(mid) + '">引用</button></div>';
    }).join('') : '<p class="action-hint">无匹配素材。</p>';
  }).catch(function () { list.innerHTML = '<p class="action-hint">素材查询失败。</p>'; });
}

function wbToggleFocus() {
  if (WB._preFocus) {
    WB.leftOpen = WB._preFocus.l;
    WB.rightOpen = WB._preFocus.r;
    WB._preFocus = null;
  } else {
    WB._preFocus = { l: WB.leftOpen, r: WB.rightOpen };
    WB.leftOpen = false;
    WB.rightOpen = false;
  }
  wbApplyLayout();
}

A.wbSync = function (tab) {
  ensureDiffCss();
  if (tab && tab !== 'edit' && WB_RIGHT.indexOf(tab) >= 0) {
    WB.rightTab = tab;
    WB.rightOpen = true;
  }
  wbApplyLayout();
  wbRenderOutline();
  if (tab === 'preview') wbSetPvMode(WB.pvMode);
};

A.wbInit = function () {
  ensureDiffCss();
  wbSetLeftTab(WB.leftTab);
  wbSetPvMode(WB.pvMode);
  wbApplyLayout();
  wbRenderOutline();
  if (WB.bound) return;
  WB.bound = true;
  if (g('wb-toggle-left')) g('wb-toggle-left').addEventListener('click', function () { WB.leftOpen = !WB.leftOpen; WB._preFocus = null; wbApplyLayout(); });
  if (g('wb-toggle-right')) g('wb-toggle-right').addEventListener('click', function () { WB.rightOpen = !WB.rightOpen; WB._preFocus = null; wbApplyLayout(); });
  if (g('wb-left')) g('wb-left').addEventListener('click', function (e) {
    var x = e.target.closest('[data-wb-left]'); if (x) { wbSetLeftTab(x.getAttribute('data-wb-left')); return; }
    x = e.target.closest('[data-wb-line]'); if (x) { scrollEditorToLine(+x.getAttribute('data-wb-line')); return; }
    x = e.target.closest('[data-wb-ins]');
    if (x) {
      var mid = String(x.getAttribute('data-wb-ins-id') || '').trim();
      var tok = mid ? ('[@' + mid + ']') : ('\n> 引用：' + x.getAttribute('data-wb-ins') + '\n');
      var wb = window.__msDist && window.__msDist.workbench;
      var sh = wb && wb.getShell ? wb.getShell() : null;
      var ed = window.__mdpubEditor, ea = g('edit-area');
      if (sh && sh.insertAtCursor) {
        sh.insertAtCursor(tok);
        var v = sh.getValue ? sh.getValue() : '';
        if (ea && v) ea.value = v;
        if (ed && ed.cm && v && ed.cm.getValue() !== v) ed.cm.setValue(v);
        if (typeof state !== 'undefined') state.saveSt = 'dirty';
        if (typeof updateStatusbar === 'function') updateStatusbar();
      } else if (ed && ed.cm && ed.cm.replaceSelection) {
        ed.cm.replaceSelection(tok, 'end');
      } else if (ed && ed.insertText) {
        ed.insertText(tok);
      } else if (ea) {
        var s0 = ea.selectionStart != null ? ea.selectionStart : ea.value.length;
        var s1 = ea.selectionEnd != null ? ea.selectionEnd : s0;
        ea.value = ea.value.slice(0, s0) + tok + ea.value.slice(s1);
        ea.selectionStart = ea.selectionEnd = s0 + tok.length;
        ea.dispatchEvent(new Event('input', { bubbles: true }));
      }
      if (typeof toast === 'function') toast(mid ? ('已插入 ' + tok) : '已插入素材引用', 'success');
    }
  });
  if (g('wb-mat-q')) g('wb-mat-q').addEventListener('input', function () {
    var q = this.value;
    clearTimeout(WB.mt);
    WB.mt = setTimeout(function () { wbSearchMaterials(q); }, 260);
  });
  if (g('panel-preview')) g('panel-preview').addEventListener('click', function (e) {
    var b = e.target.closest('[data-pv-mode]');
    if (b) wbSetPvMode(b.getAttribute('data-pv-mode'));
  });
  var rz = g('wb-resizer');
  if (rz) {
    rz.addEventListener('pointerdown', function (e) {
      var grid = g('wb-grid');
      if (!grid || !WB.rightOpen) return;
      rz.setPointerCapture(e.pointerId);
      rz.classList.add('is-drag');
      var sx = e.clientX, sw = WB.rightWidth;
      document.querySelectorAll('#wb-right iframe').forEach(function (f) { f.style.pointerEvents = 'none'; });
      function mv(ev) {
        WB.rightWidth = Math.max(320, Math.min(680, Math.round(sw + (sx - ev.clientX))));
        grid.style.setProperty('--wb-r', WB.rightWidth + 'px');
      }
      function up() {
        rz.classList.remove('is-drag');
        document.querySelectorAll('#wb-right iframe').forEach(function (f) { f.style.pointerEvents = ''; });
        rz.removeEventListener('pointermove', mv);
        rz.removeEventListener('pointerup', up);
        rz.removeEventListener('pointercancel', up);
        wbSave();
      }
      rz.addEventListener('pointermove', mv);
      rz.addEventListener('pointerup', up);
      rz.addEventListener('pointercancel', up);
    });
  }
  var ea = g('edit-area');
  if (ea) {
    ea.addEventListener('input', function () {
      clearTimeout(WB.ot);
      WB.ot = setTimeout(wbRenderOutline, 260);
    });
  }
  var pe = g('panel-edit');
  if (pe && typeof MutationObserver === 'function') {
    new MutationObserver(function () {
      var on = pe.classList.contains('editor-focus');
      if (on && !WB._preFocus) {
        WB._preFocus = { l: WB.leftOpen, r: WB.rightOpen };
        WB.leftOpen = false;
        WB.rightOpen = false;
        wbApplyLayout();
      } else if (!on && WB._preFocus) {
        WB.leftOpen = WB._preFocus.l;
        WB.rightOpen = WB._preFocus.r;
        WB._preFocus = null;
        wbApplyLayout();
      }
    }).observe(pe, { attributes: true, attributeFilter: ['class'] });
  }
  document.addEventListener('keydown', function (e) {
    if (e.isComposing || e.keyCode === 229 || e.defaultPrevented) return;
    if (e.key === 'F11' && g('view-article') && !g('view-article').hidden && !window.__mdpubEditor) {
      e.preventDefault();
      wbToggleFocus();
    }
  });
};

function g(id) { return document.getElementById(id); }
function dc() { return window.__msDiffCore; }
function loadDiffCore() {
  if (dc()) return Promise.resolve(dc());
  return __loadScript('assets/article-diff-core.js').then(function () {
    if (!dc()) throw new Error('Diff 引擎未就绪');
    return dc();
  });
}

function showErr(msg) {
  var e = g('art-apply-err');
  if (e) { e.hidden = false; e.textContent = msg; }
  else if (typeof toast === 'function') toast(msg, 'error');
}
function clearErr() {
  var e = g('art-apply-err');
  if (e) { e.hidden = true; e.textContent = ''; }
}

function snapStatuses() {
  return S.hunks.map(function (h) { return h.status; });
}
function applyStatuses(arr) {
  for (var i = 0; i < S.hunks.length && i < arr.length; i++) {
    S.hunks[i].status = arr[i];
  }
}
function pushDecision(mutator) {
  if (S.stale) return;
  var prev = snapStatuses();
  mutator();
  var next = snapStatuses();
  var changed = false;
  for (var i = 0; i < prev.length; i++) {
    if (prev[i] !== next[i]) { changed = true; break; }
  }
  if (!changed) return;
  S.undoStack.push({ prev: prev, next: next });
  if (S.undoStack.length > 100) S.undoStack.shift();
  S.redoStack = [];
  renderSession();
}

A.undo = function () {
  if (!S.undoStack.length) return false;
  var step = S.undoStack.pop();
  S.redoStack.push(step);
  applyStatuses(step.prev);
  renderSession();
  return true;
};
A.redo = function () {
  if (!S.redoStack.length) return false;
  var step = S.redoStack.pop();
  S.undoStack.push(step);
  applyStatuses(step.next);
  renderSession();
  return true;
};

function stats() {
  var acc = 0, rej = 0, pend = 0;
  for (var i = 0; i < S.hunks.length; i++) {
    var st = S.hunks[i].status;
    if (st === 'accepted') acc++;
    else if (st === 'rejected') rej++;
    else pend++;
  }
  return { total: S.hunks.length, accepted: acc, rejected: rej, pending: pend, decided: acc + rej };
}

function scrollEditorToLine(line0) {
  try {
    var ed = window.__mdpubEditor;
    if (ed && ed.cm) {
      var cm = ed.cm;
      var ln = Math.max(0, Math.min(line0, cm.lastLine()));
      cm.scrollIntoView({ line: ln, ch: 0 }, 90);
      cm.setCursor({ line: ln, ch: 0 });
      var mark = cm.addLineClass(ln, 'background', 'wb-hl-line');
      setTimeout(function () { try { cm.removeLineClass(mark, 'background', 'wb-hl-line'); } catch (e) {} }, 1200);
      return;
    }
    var ea = g('edit-area');
    if (ea) {
      var lh = parseFloat(getComputedStyle(ea).lineHeight) || 20;
      ea.scrollTop = Math.max(0, (line0 - 2) * lh);
    }
  } catch (e) {}
}

function writeToEditor(merged) {
  var ea = g('edit-area');
  S.internalWrite = true;
  try {
    var ed = window.__mdpubEditor;
    if (ed && ed.cm) {
      var cm = ed.cm;
      cm.operation(function () {
        var last = cm.lastLine();
        cm.replaceRange(
          merged,
          { line: 0, ch: 0 },
          { line: last, ch: cm.getLine(last).length },
          '+ai-apply'
        );
      });
    } else if (ea) {
      ea.value = merged;
      ea.dispatchEvent(new Event('input', { bubbles: true }));
    }
  } finally {
    S.internalWrite = false;
  }
}

function renderHunkCard(h) {
  var l1 = h.oldStart + 1;
  var l2 = Math.max(l1, h.oldEnd);
  var rangeLabel = h.kind === 'insert' ? ('L' + l1 + ' 插入') : (l1 === l2 ? ('L' + l1) : ('L' + l1 + '–L' + l2));
  var stCls = h.status === 'accepted' ? ' is-acc' : (h.status === 'rejected' ? ' is-rej' : '');
  var linesHtml = '';
  for (var i = 0; i < h.contextBefore.length; i++) {
    linesHtml += '<div class="dh-line dh-ctx">  ' + esc(h.contextBefore[i]) + '</div>';
  }
  for (var j = 0; j < h.oldLines.length; j++) {
    linesHtml += '<div class="dh-line dh-del">- ' + esc(h.oldLines[j]) + '</div>';
  }
  for (var k = 0; k < h.newLines.length; k++) {
    linesHtml += '<div class="dh-line dh-add">+ ' + esc(h.newLines[k]) + '</div>';
  }
  for (var m = 0; m < h.contextAfter.length; m++) {
    linesHtml += '<div class="dh-line dh-ctx">  ' + esc(h.contextAfter[m]) + '</div>';
  }
  return '<div class="dh-card' + stCls + '" data-hid="' + esc(h.id) + '">' +
    '<div class="dh-head">' +
      '<span class="dh-range">' + esc(rangeLabel) + '</span>' +
      '<span class="badge ' + (h.status === 'accepted' ? 'pass' : h.status === 'rejected' ? 'warn' : 'queued') + '">' +
        (h.status === 'accepted' ? '已采纳' : h.status === 'rejected' ? '已拒绝' : '待决') +
      '</span>' +
      '<span style="flex:1"></span>' +
      '<button class="btn btn-ghost dh-btn" type="button" data-dh-act="locate" data-dh-idx="' + h.index + '">定位</button>' +
      '<button class="btn dh-btn' + (h.status === 'accepted' ? ' btn-primary' : '') + '" type="button" data-dh-act="accept" data-dh-idx="' + h.index + '">✓ 采纳</button>' +
      '<button class="btn dh-btn" type="button" data-dh-act="reject" data-dh-idx="' + h.index + '">✕ 拒绝</button>' +
      '<button class="btn btn-ghost dh-btn" type="button" data-dh-act="reset" data-dh-idx="' + h.index + '" title="重置待决">↺</button>' +
    '</div>' +
    '<div class="dh-body">' + linesHtml + '</div>' +
  '</div>';
}

function renderSession() {
  var host = g('art-diff-stage');
  if (!host) return;
  if (!S.open) {
    host.innerHTML = '<p class="action-hint">暂无进行中的 Diff 审校。可在「操作」面板点击「应用批注改写」或「应用质量环修复」发起逐块审校。</p>';
    return;
  }
  var st = stats();
  var isDirty = !!(state.editLoaded && state.editPath === S.path && state.saveSt === 'dirty');
  var canDiskApply = !S.stale && st.accepted > 0 && !isDirty && S.source !== 'draft';
  var canEditorApply = !S.stale && st.accepted > 0;
  var staleBanner = S.stale
    ? '<div class="dh-stale" role="status">⚠ 正文已变动，旧行号已失效。<button class="btn btn-primary dh-btn" type="button" id="dh-recompute">基于最新正文重算 Diff</button></div>'
    : '';
  var headHtml = '<div class="dh-summary">' +
    '<div class="dh-meta"><b>' + esc(SRC[S.source] || S.source) + '</b>' +
      (S.annotCount ? ' · ' + S.annotCount + ' 条批注' : '') + ' · ' +
      '<span>已决 ' + st.decided + ' / 共 ' + st.total + ' 块（采纳 ' + st.accepted + ' · 拒绝 ' + st.rejected + '）</span>' +
    '</div>' +
    '<div class="dh-toolbar">' +
      '<button class="btn dh-btn" type="button" id="dh-acc-all"' + (S.stale || !st.total ? ' disabled' : '') + '>全部采纳</button>' +
      '<button class="btn dh-btn" type="button" id="dh-rej-all"' + (S.stale || !st.total ? ' disabled' : '') + '>全部拒绝</button>' +
      '<button class="btn btn-ghost dh-btn" type="button" id="dh-undo"' + (!S.undoStack.length ? ' disabled' : '') + ' title="撤销上步审校决定 (⌘Z)">撤销决定</button>' +
      '<button class="btn btn-ghost dh-btn" type="button" id="dh-close">关闭审校</button>' +
    '</div>' +
    staleBanner +
    '<p class="action-hint" id="art-apply-err" role="alert" hidden></p>' +
  '</div>';

  var listHtml = st.total
    ? '<div class="dh-list">' + S.hunks.map(renderHunkCard).join('') + '</div>'
    : '<p class="action-hint">没有可应用的改动：候选文本与当前正文一致。</p>';

  var footHint = isDirty
    ? '当前编辑器有未保存修改：请先「写入编辑器」审阅后再 ⌘S 保存。'
    : '应用并保存前会自动备份，可在「版本」面板回退（保留 5 份）。';
  var footHtml = '<div class="dh-foot">' +
    '<span class="action-hint" id="art-apply-bk">' + esc(footHint) + '</span>' +
    '<div class="dh-foot-ops">' +
      '<button class="btn" type="button" id="dh-to-editor"' + (canEditorApply ? '' : ' disabled') + '>写入编辑器</button>' +
      '<button class="btn btn-primary" type="button" id="art-apply-go"' + (canDiskApply ? '' : ' disabled') + '>应用并保存</button>' +
    '</div>' +
  '</div>';

  host.innerHTML = '<div class="art-apply" tabindex="-1">' + headHtml + listHtml + footHtml + '</div>';
}

function ensureDiffCss() {
  if (g('dh-css')) return;
  var st = document.createElement('style');
  st.id = 'dh-css';
  st.textContent =
    '.dh-summary{display:flex;flex-direction:column;gap:6px;margin-bottom:10px}' +
    '.dh-meta{font-size:12px;color:var(--ink-2)}' +
    '.dh-toolbar,.dh-foot-ops{display:flex;flex-wrap:wrap;gap:6px;align-items:center}' +
    '.dh-btn{padding:3px 8px;font-size:12px}' +
    '.dh-stale{display:flex;align-items:center;gap:8px;padding:8px;border:1px solid var(--amber);border-radius:var(--radius-btn);background:color-mix(in srgb,var(--amber) 10%,var(--paper-1));font-size:12px}' +
    '.dh-list{display:flex;flex-direction:column;gap:8px}' +
    '.dh-card{border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);overflow:hidden}' +
    '.dh-card.is-acc{border-color:var(--jade)}.dh-card.is-rej{opacity:.65}' +
    '.dh-head{display:flex;align-items:center;gap:6px;padding:6px 8px;background:var(--tint);border-bottom:1px solid var(--line-1);font-size:12px}' +
    '.dh-range{font-family:var(--font-mono);font-weight:600}' +
    '.dh-body{font:12px/18px var(--font-mono);overflow-x:auto;padding:4px 0}' +
    '.dh-line{padding:0 8px;white-space:pre-wrap;word-break:break-word}' +
    '.dh-ctx{color:var(--ink-2)}' +
    '.dh-del{background:color-mix(in srgb,var(--crimson) 12%,transparent);color:var(--crimson)}' +
    '.dh-add{background:color-mix(in srgb,var(--jade) 12%,transparent);color:var(--jade)}' +
    '.dh-foot{display:flex;flex-direction:column;gap:8px;margin-top:10px;padding-top:8px;border-top:1px solid var(--line-1)}' +
    '.wb-ltabs,.wb-rtabs{display:flex;flex-wrap:wrap;gap:2px;padding:4px 6px;border-bottom:1px solid var(--line-1);margin:0}' +
    '.wb-lpane{flex:1;overflow:auto;padding:8px}.wb-rbody{flex:1;overflow:auto;padding:10px}' +
    '.wb-resizer{cursor:col-resize;user-select:none}.wb-resizer:hover,.wb-resizer.is-drag{background:color-mix(in srgb,var(--vermilion) 28%,transparent);border-radius:3px}' +
    '.wb-ol-item{display:block;width:100%;text-align:left;border:0;background:0 0;padding:4px 6px;border-radius:4px;font-size:12px;color:var(--ink-1);cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
    '.wb-ol-item:hover{background:var(--tint)}.wb-ol-2{padding-left:14px}.wb-ol-3{padding-left:22px}.wb-ol-4{padding-left:30px}' +
    '.wb-mat-list{margin-top:8px;display:flex;flex-direction:column;gap:6px}' +
    '.wb-mat-row{display:flex;align-items:center;gap:6px;padding:6px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);font-size:12px;background:var(--paper-0)}' +
    '.wb-mat-row span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}' +
    '.wb-pv-sw{display:flex;gap:6px;margin-bottom:8px}.wb-pv-sw .is-active{border-color:var(--vermilion);color:var(--vermilion)}' +
    '.wb-hl-line{background:color-mix(in srgb,var(--amber) 24%,transparent)!important}';
  document.head.appendChild(st);
}
function bindHost() {
  ensureDiffCss();
  var host = g('art-diff-stage');
  if (!host || host._dhBound) return;
  host._dhBound = true;
  host.addEventListener('click', function (e) {
    var btn = e.target.closest('button');
    if (!btn) return;
    if (btn.id === 'dh-acc-all') {
      pushDecision(function () { S.hunks.forEach(function (h) { h.status = 'accepted'; }); });
      return;
    }
    if (btn.id === 'dh-rej-all') {
      pushDecision(function () { S.hunks.forEach(function (h) { h.status = 'rejected'; }); });
      return;
    }
    if (btn.id === 'dh-undo') { A.undo(); return; }
    if (btn.id === 'dh-close') { A.close(); return; }
    if (btn.id === 'dh-recompute') { A.recompute(); return; }
    if (btn.id === 'dh-to-editor') { A.applyToEditor(); return; }
    if (btn.id === 'art-apply-go') { A.go(); return; }
    var act = btn.getAttribute('data-dh-act');
    if (!act) return;
    var idx = +btn.getAttribute('data-dh-idx');
    var h = S.hunks[idx];
    if (!h) return;
    if (act === 'locate') { scrollEditorToLine(h.oldStart); return; }
    if (act === 'accept') { pushDecision(function () { h.status = 'accepted'; }); return; }
    if (act === 'reject') { pushDecision(function () { h.status = 'rejected'; }); return; }
    if (act === 'reset') { pushDecision(function () { h.status = 'pending'; }); return; }
  });
  host.addEventListener('keydown', function (e) {
    if (e.isComposing || e.keyCode === 229) return;
    if ((e.metaKey || e.ctrlKey) && (e.key === 'z' || e.key === 'Z')) {
      e.preventDefault();
      e.stopPropagation();
      if (e.shiftKey) A.redo();
      else A.undo();
    } else if ((e.metaKey || e.ctrlKey) && (e.key === 'y' || e.key === 'Y')) {
      e.preventDefault();
      e.stopPropagation();
      A.redo();
    }
  });
}

function bindEditorStaleWatch() {
  var ea = g('edit-area');
  if (!ea || ea._dhStaleBound) return;
  ea._dhStaleBound = true;
  ea.addEventListener('input', function () {
    if (S.internalWrite || !S.open || S.stale) return;
    if (S.path && state.editPath === S.path) {
      S.stale = true;
      renderSession();
    }
  });
}

A.open = function (source, opts) {
  opts = opts || {};
  var path = opts.path || A.path || state.detailPath;
  if (!path) return;
  A.path = path;
  A.source = source;
  var myGen = ++S.gen;
  S.open = true;
  S.path = path;
  S.source = source;
  S.stale = false;
  S.undoStack = [];
  S.redoStack = [];
  S.hunks = [];
  S.annotCount = 0;
  if (source === 'annotated') {
    getJSON('/api/annotations?path=' + encodeURIComponent(path)).then(function (r) {
      if (myGen === S.gen) { S.annotCount = (r && r.annotations ? r.annotations.length : 0); renderSession(); }
    }, function () {});
  }

  if (typeof setTab === 'function') setTab('diff', false);
  bindHost();
  bindEditorStaleWatch();
  var host = g('art-diff-stage');
  if (host) host.innerHTML = '<p class="action-hint">正在计算分段 Diff…</p>';

  loadDiffCore().then(function (core) {
    if (myGen !== S.gen) return;
    var oldP;
    if (typeof opts.oldText === 'string') {
      oldP = Promise.resolve(opts.oldText);
    } else if (state.editLoaded && state.editPath === path && g('edit-area')) {
      oldP = Promise.resolve(g('edit-area').value);
    } else {
      oldP = getJSON('/api/article/body?path=' + encodeURIComponent(path)).then(function (r) { return r.content || ''; });
    }
    var newP;
    if (typeof opts.newText === 'string') {
      newP = Promise.resolve(opts.newText);
    } else {
      var suf = SUF[source];
      if (!suf) return Promise.reject(new Error('不支持的 Diff 来源: ' + source));
      var prod = path.replace(/\.md$/, '') + suf;
      newP = getJSON('/api/article/body?path=' + encodeURIComponent(prod)).then(function (r) { return r.content || ''; });
    }
    return Promise.all([oldP, newP]).then(function (pair) {
      if (myGen !== S.gen || A.path !== path) return;
      S.baseText = pair[0];
      S.newText = pair[1];
      S.baseSha256 = core.sha256Hex(S.baseText);
      S.hunks = core.computeHunks(S.baseText, S.newText, 2);
      renderSession();
    });
  }).catch(function (err) {
    if (myGen !== S.gen) return;
    renderSession();
    showErr('读取' + (SRC[source] || source) + '产物失败：' + ((err && err.message) || err));
  });
};

A.recompute = function () {
  if (!S.open || !dc()) return;
  var ea = g('edit-area');
  var latest = (state.editLoaded && state.editPath === S.path && ea) ? ea.value : S.baseText;
  S.baseText = latest;
  S.baseSha256 = dc().sha256Hex(latest);
  S.hunks = dc().computeHunks(S.baseText, S.newText, 2);
  S.undoStack = [];
  S.redoStack = [];
  S.stale = false;
  renderSession();
};

A.close = function () {
  S.gen++;
  S.open = false;
  S.hunks = [];
  S.annotCount = 0;
  S.undoStack = [];
  S.redoStack = [];
  S.stale = false;
  renderSession();
};

A.applyToEditor = function () {
  if (!S.open || S.stale || !dc()) return;
  var st = stats();
  if (!st.accepted) { showErr('请至少采纳 1 个改动块'); return; }
  var merged = dc().buildMergedText(S.baseText, S.hunks);
  writeToEditor(merged);
  A.applied = st.accepted;
  A.close();
  if (typeof toast === 'function') {
    toast('已将 ' + st.accepted + ' 处改动写入编辑器（未落盘，可 ⌘Z 整体撤销或 ⌘S 保存）', 'success');
  }
};

A.go = function () {
  if (!S.open || S.stale || !dc()) return;
  var patch = dc().hunksToPatchPayload(S.hunks);
  if (!patch.length) { showErr('请至少采纳 1 个改动块'); return; }
  var go = g('art-apply-go');
  if (go) { go.disabled = true; go.textContent = '应用中…'; }
  clearErr();
  var payload = {
    confirm: true,
    article: S.path,
    source: S.source,
    scope: 'hunks',
    base_sha256: S.baseSha256,
    hunks: patch
  };
  postJSON('/api/article/apply', payload).then(function (x) {
    A.applied = x.applied;
    A.close();
    if (typeof toast === 'function') {
      toast('已应用 ' + x.applied + ' 处改正，原稿已备份（保留 5 份）', 'success', {
        label: '打开备份',
        fn: function () { setTab('versions', true); }
      });
    }
    state.editLoaded = 0;
    return loadDetail(A.path, true).then(function () { viewRepaint('article'); });
  }, function (e) {
    if (go) { go.disabled = false; go.textContent = '应用并保存'; }
    showErr((e && e.message) || '应用失败（若正文已变更请点刷新重算）');
  });
};
})();
