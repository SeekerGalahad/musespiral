// @view:book
// Tier C F0（2026-12-04）：#book 书稿视图壳层（04 §2.3 产物表「视图脚本」行）。
// 职责：路由两态互斥（书架 ⇄ 写作台）· 书架（列表 / 首次使用空态 / 失败重试，
// updated_at 倒序，返回书架零请求）· 新建 / 导入 / 编译三对话框（04 §4.5 #1–3，
// 壳层渲染进 #bk-dlg-host）· 装载写作台块（window.__msDist.loadBookDesk，缓存
// Promise；失败占位 + 重试，不拖垮书架）· hashchange 离开 #book 触发
// handle.flushSave()（草稿写入在块内 draftGuard）· ≤1280px 抽屉 inert 与跨断点
// 同步（04 §4.1）。SSE 订阅在写作台块内统一注册（04 §五）；路由解析/写回在壳
// 内有与 frontend/src/views/book_desk.ts::parseBookRoute/serializeBookRoute 同
// 语义的逐字段实现（双轨边界无法共享模块；两侧由 tests 双向锁住）。
// 接口形状按 01 §0.5 契约（C0/C1 后端落地前，tests 用 fetch 拦截模拟网络）。
var BK = { list: null, seq: 0, slug: '', slugFor: '', route: null, handle: null, lastFocus: null, bound: false };

function bkHosts() {
  return { head: $('bk-desk-head'), tree: $('bk-tree'), editor: $('bk-editor'), panel: $('bk-panel'), msg: $('bk-msg'), dialog: $('bk-dlg-host') };
}
// 写作台内联消息区（04 §4.1：常驻占位一行高，不用全局 toast、不占状态栏）
function bkMsg(text, kind, action) {
  var m = $('bk-msg');
  if (!m) { toast(text, kind === 'err' ? ER : OK); return; }
  m.innerHTML = '';
  m.setAttribute('data-k', kind || '');
  if (kind === 'err') m.setAttribute('role', 'alert'); else m.setAttribute('role', 'status');
  if (text) m.appendChild(document.createTextNode(text));
  if (action) {
    var b = document.createElement('button');
    b.className = 'btn btn-sm';
    b.type = 'button';
    b.textContent = action.label;
    b.addEventListener('click', function () { m.innerHTML = ''; m.setAttribute('data-k', ''); action.run(); });
    m.appendChild(b);
  }
}
// ── 路由（与 book_desk.ts::parseBookRoute/serializeBookRoute 同语义） ──
var BK_TABS = ['scene', 'codex', 'hooks', 'props', 'derive'];
function bkParseRoute(params) {
  var slug = (params.get('slug') || '').trim();
  if (!slug) return null;
  var rawTab = params.get('tab') || '';
  var tab = BK_TABS.indexOf(rawTab) >= 0 ? rawTab : 'scene';
  return { slug: slug, node: params.get('node') || undefined, scene: params.get('scene') || undefined, tab: tab };
}
function bkSerializeRoute(r) {
  var s = 'slug=' + encodeURIComponent(r.slug);
  if (r.node) s += '&node=' + encodeURIComponent(r.node);
  if (r.scene) s += '&scene=' + encodeURIComponent(r.scene);
  if (r.tab && r.tab !== 'scene') s += '&tab=' + encodeURIComponent(r.tab);
  return s;
}
// 换章 / 换场 / 换页签写回参数：replaceState（刷新可复原，不产后退记录；04 §2.2）
function bkOnRoute(patch) {
  if (!BK.route) return;
  var k;
  for (k in patch) BK.route[k] = patch[k];
  history.replaceState(null, '', '#book?' + bkSerializeRoute(BK.route));
}
// 目录名从书名/来源生成（04 §4.5 #1；后端契约 §3.29 slug ^[a-z0-9][a-z0-9_-]{0,63}$）。
// ASCII 标题取字母数字；纯中文标题无法音译时用确定性短哈希（同名恒同 slug，重复创建即被后端拒）。
function bkSlug(text) {
  var s = String(text || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48);
  if (!s || !/^[a-z0-9]/.test(s)) {
    var h = 5381, i;
    var t = String(text || 'book');
    for (i = 0; i < t.length; i++) h = ((h << 5) + h + t.charCodeAt(i)) >>> 0;
    s = 'book-' + h.toString(36);
  }
  return s;
}
// ── 书架 ──
function bkRelTime(iso) {
  if (!iso) return '';
  var d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  var now = new Date(), pad = function (x) { return String(x).padStart(2, '0'); };
  var hm = pad(d.getHours()) + ':' + pad(d.getMinutes());
  var day = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  var diff = Math.round((today - day) / 86400000);
  if (diff === 0) return '今天 ' + hm;
  if (diff === 1) return '昨天 ' + hm;
  return (d.getMonth() + 1) + ' 月 ' + d.getDate() + ' 日';
}
function bkPaintShelf() {
  var box = $('bk-shelf');
  if (!box) return;
  var list = BK.list || [];
  var h = '<div class="bk-page-head"><div><h1>书稿</h1><p class="bk-lead">' + list.length + ' 部 · 卷章场都是磁盘上的 Markdown</p></div>'
    + '<div class="bk-page-actions"><button class="btn" id="bk-import-btn" type="button">导入</button>'
    + '<button class="btn btn-primary" id="bk-new-btn" type="button">新建书稿</button></div></div>';
  if (!list.length) {
    // 首次使用空态：三种起点说全（04 §三）
    h += '<div class="bk-empty" data-k="guide"><h2>从一句话大纲，或者从已有的稿子开始</h2>'
      + '<p>三种起点：新建空书稿、把已有的小说 TXT 按章节切开、把创作工坊里的小说会话升级成书稿。定稿之后，设定、伏笔和多声线有声书都从这一份稿子长出来。</p>'
      + '<div class="bk-page-actions"><button class="btn" id="bk-import-btn" type="button">导入已有稿子</button>'
      + '<button class="btn btn-primary" id="bk-new-btn" type="button">新建书稿</button></div></div>';
    box.innerHTML = h;
    on2('bk-new-btn', bkDlgNew);
    on2('bk-import-btn', bkDlgImport);
    return;
  }
  h += '<div class="bk-shelf-grid">';
  list.forEach(function (b) {
    var target = Number(b.target_chars || b.target || 0);
    var chars = Number(b.chars || 0);
    var pct = target ? Math.min(100, Math.round(chars / target * 100)) : 100;
    var warn = b.alerts && b.alerts.hooks_overdue ? '<span class="badge badge-warn">' + Number(b.alerts.hooks_overdue) + ' 条伏笔逾期</span>' : '';
    var foot = b.last_node_title ? '最近编辑 ' + bkRelTime(b.updated_at) + ' · ' + esc(b.last_node_title) : '最近编辑 ' + bkRelTime(b.updated_at);
    h += '<article class="bk-book-card" tabindex="0" role="button" data-bkslug="' + esc(b.slug) + '" aria-label="打开《' + esc(b.title || b.slug) + '">'
      + '<div class="bk-book-top"><span class="bk-kind-tag">' + esc(b.kind || '长篇') + '</span>' + warn + '</div>'
      + '<h2>' + esc(b.title || b.slug) + '</h2>'
      + '<p class="bk-book-meta">' + Number(b.chapters || 0) + ' 章 · ' + Number(chars).toLocaleString('zh-CN') + (target ? ' / ' + Number(target).toLocaleString('zh-CN') + ' 字' : ' 字') + '</p>'
      + '<div class="bar" role="progressbar" aria-valuenow="' + pct + '" aria-valuemin="0" aria-valuemax="100" aria-label="全书进度"><span style="width:' + pct + '%"></span></div>'
      + '<p class="bk-book-foot">' + foot + '</p></article>';
  });
  h += '</div>';
  box.innerHTML = h;
  on2('bk-new-btn', bkDlgNew);
  on2('bk-import-btn', bkDlgImport);
  QA('.bk-book-card', box).forEach(function (card) {
    var open = function () { location.hash = 'book?slug=' + encodeURIComponent(card.getAttribute('data-bkslug') || ''); };
    card.addEventListener('click', open);
    card.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); }
    });
  });
}
async function bkLoadShelf(force) {
  if (BK.list && !force) { bkPaintShelf(); return; }
  var g = ++BK.seq;
  $('bk-shelf').innerHTML = '<div class="bk-page-head"><div><h1>书稿</h1></div></div><div class="bk-shelf-grid">' + skelCards(4) + '</div>';
  try {
    var d = await getJSON('/api/books');
    if (g !== BK.seq) return;
    BK.list = (d.books || []).slice().sort(function (a, b) {
      return String(b.updated_at || '').localeCompare(String(a.updated_at || ''));
    });
    bkPaintShelf();
  } catch (err) {
    if (g !== BK.seq) return;
    // 读列表失败 ≠ 空书架：给原因 + 重试（04 §三）
    $('bk-shelf').innerHTML = '<div class="bk-page-head"><div><h1>书稿</h1></div></div>'
      + '<div class="bk-empty"><h2>书架读取失败</h2><p>' + esc(err.message || '服务未响应') + '</p>'
      + '<div class="bk-page-actions"><button class="btn" id="bk-shelf-retry" type="button">重试</button></div></div>';
    on2('bk-shelf-retry', function () { void bkLoadShelf(true); });
  }
}
// ── 对话框基础设施（焦点困住 + Esc 取消 + 焦点回归；04 §4.5 共同规则） ──
function bkOpenDlg(inner, wide) {
  BK.lastFocus = document.activeElement;
  var host = $('bk-dlg-host');
  host.innerHTML = '';
  var bd = document.createElement('div');
  bd.className = 'bk-dlg-backdrop';
  var dlg = document.createElement('div');
  dlg.className = 'bk-dlg' + (wide ? ' bk-dlg-wide' : '');
  dlg.setAttribute('role', 'dialog');
  dlg.setAttribute('aria-modal', 'true');
  dlg.setAttribute('aria-labelledby', 'bk-dlg-title');
  bd.appendChild(dlg);
  host.appendChild(bd);
  $('bk-shelf').setAttribute('inert', '');
  $('bk-desk').setAttribute('inert', '');
  dlg.innerHTML = inner;
  bd.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { e.preventDefault(); bkCloseDlg(); }
    else if (e.key === 'Tab') {
      var f = QA('button,input,select,textarea,[href]', dlg).filter(function (x) { return !x.disabled && x.offsetParent !== null; });
      if (!f.length) return;
      var i = f.indexOf(document.activeElement);
      if (e.shiftKey && (i <= 0)) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && (i < 0 || i === f.length - 1)) { e.preventDefault(); f[0].focus(); }
    }
  });
  return dlg;
}
function bkCloseDlg() {
  var host = $('bk-dlg-host');
  host.innerHTML = '';
  $('bk-shelf').removeAttribute('inert');
  $('bk-desk').removeAttribute('inert');
  if (BK.lastFocus && document.contains(BK.lastFocus)) BK.lastFocus.focus();
  BK.lastFocus = null;
}
function bkCheckRow(level, title, detail) {
  var ico = level === 'ok' ? 'check' : (level === 'error' ? 'error' : 'warning');
  return '<div class="bk-check" data-k="' + level + '"><span class="bk-check-ico">' + I(ico) + '</span>'
    + '<div class="bk-check-t"><strong>' + esc(title) + '</strong>' + (detail ? '<small>' + esc(detail) + '</small>' : '') + '</div></div>';
}
// ── 对话框 1：新建书稿（空书名回车拦下、焦点回书名框；04 §八 #1） ──
function bkDlgNew() {
  var dlg = bkOpenDlg('<h2 id="bk-dlg-title">新建书稿</h2>'
    + '<div class="bk-field"><label for="bk-nb-title">书名</label><input class="input" id="bk-nb-title" type="text">'
    + '<p class="hint">目录名从书名生成，中文标题只显示在书里；改名不断历史。</p>'
    + '<p class="bk-field-error" id="bk-nb-err" role="alert" hidden></p></div>'
    + '<div class="bk-field"><label for="bk-nb-kind">类型</label><select class="input" id="bk-nb-kind"><option value="novel">长篇小说</option><option value="shorts">短篇小说集</option><option value="course">课程或专栏</option></select></div>'
    + '<div class="bk-field"><label for="bk-nb-target">目标字数</label><input class="input" id="bk-nb-target" type="text" inputmode="numeric" value="300000"></div>'
    + '<div class="bk-field" id="bk-nb-tpl-f" hidden><label for="bk-nb-tpl">拆书节拍配方</label>'
    + '<select class="input" id="bk-nb-tpl"><option value="blank">不使用模板（空白书稿）</option></select>'
    + '<p class="hint">套用配方后首章自动携带模板节拍表，正文照常从零写。</p></div>'
    + '<div class="bk-dlg-foot"><button class="btn" id="bk-nb-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-nb-go" type="button">创建</button></div>');
  var ti = $('bk-nb-title');
  ti.focus();
  ti.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); bkCreate(); } });
  on2('bk-nb-cancel', bkCloseDlg);
  on2('bk-nb-go', bkCreate);
  bkFillTemplates();
  void dlg;
}
// B1-S3：拆书配方下拉（GET /api/deconstruct 的 templates；失败静默隐藏、不阻塞建书）
function bkFillTemplates() {
  getJSON('/api/deconstruct').then(function (d) {
    var sel = $('bk-nb-tpl'), wrap = $('bk-nb-tpl-f');
    var list = (d && d.templates) || [];
    if (!sel || !wrap || !list.length) return;
    list.forEach(function (t) {
      if (!t || !t.name) return;
      var o = document.createElement('option');
      o.value = String(t.name);
      o.textContent = String(t.name) + (t.beats ? '（' + Number(t.beats) + ' 拍）' : '');
      sel.appendChild(o);
    });
    wrap.hidden = false;
  }).catch(function () { /* 配方读面不可用 → 保持隐藏，建书照常 */ });
}
function bkCreate() {
  var t = ($('bk-nb-title').value || '').trim();
  if (!t) {
    var e0 = $('bk-nb-err');
    e0.textContent = '给书稿起个名字';
    e0.hidden = false;
    $('bk-nb-title').focus();
    return;
  }
  var target = parseInt(($('bk-nb-target').value || '').replace(/[^0-9]/g, ''), 10) || 0;
  var tpl = $('bk-nb-tpl');
  var template = tpl && tpl.value ? tpl.value : '';
  var go = $('bk-nb-go');
  go.disabled = true;
  var body = { confirm: true, slug: bkSlug(t), title: t, kind: $('bk-nb-kind').value, target_chars: target };
  if (template && template !== 'blank') body.template = template;
  postJSON('/api/book/create', body).then(function (r) {
    bkCloseDlg();
    BK.list = null;
    toast('书稿已创建', OK);
    var slug = (r && r.slug) || '';
    location.hash = slug ? 'book?slug=' + encodeURIComponent(slug) : '#book';
  }).catch(function (err) {
    go.disabled = false;
    var e = $('bk-nb-err');
    e.textContent = err.message || '创建失败';
    e.hidden = false;
  });
}
// ── 对话框 2：导入为书稿（来源三选一；04 §4.5 #2） ──
function bkDlgImport() {
  bkOpenDlg('<h2 id="bk-dlg-title">导入为书稿</h2><p>原文不动，导入是复制。</p>'
    + '<div class="bk-field"><label for="bk-im-src">来源</label><select class="input" id="bk-im-src">'
    + '<option value="txt">已有的小说 TXT（按「第 X 章」切章）</option>'
    + '<option value="articles">一篇或多篇文章（每篇一章）</option>'
    + '<option value="compose">创作工坊里的小说会话</option></select>'
    + '<p class="hint">切不出来的部分按 5000 字切块，并提示「未识别章节结构」。</p></div>'
    + '<div class="bk-field" id="bk-im-file-f" hidden><label for="bk-im-path">工作区内的 TXT 路径</label><input class="input" id="bk-im-path" type="text" placeholder="如 草稿.txt"><p class="hint">原文不动，导入是复制；按「第 X 章」切章，切不出来的部分按 5000 字切块。</p></div>'
    + '<div class="bk-field" id="bk-im-paths-f" hidden><label for="bk-im-paths">文章路径</label><input class="input" id="bk-im-paths" type="text" placeholder="多个路径用逗号分隔"><p class="hint">每篇成为一章，原文不动。</p></div>'
    + '<div class="bk-field" id="bk-im-session-f" hidden><label for="bk-im-session">创作工坊会话</label><input class="input" id="bk-im-session" type="text" placeholder="会话 slug"><p class="hint">按会话的章节切分落为章节，原会话保留不动。</p></div>'
    + '<p class="bk-field-error" id="bk-im-err" role="alert" hidden></p>'
    + '<div class="bk-dlg-foot"><button class="btn" id="bk-im-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-im-go" type="button">开始导入</button></div>');
  var sel = $('bk-im-src');
  var sync = function () {
    var v = sel.value;
    $('bk-im-file-f').hidden = v !== 'txt';
    $('bk-im-paths-f').hidden = v !== 'articles';
    $('bk-im-session-f').hidden = v !== 'compose';
  };
  sel.addEventListener('change', sync);
  sync();
  on2('bk-im-cancel', bkCloseDlg);
  on2('bk-im-go', function () {
    var v = sel.value;
    if (v === 'txt') {
      var path = ($('bk-im-path').value || '').trim();
      if (!path) { bkImErr('填 TXT 在工作区内的相对路径'); return; }
      bkDoImport({ src: 'txt', slug: bkSlug(path.replace(/\.[^.]+$/, '')), source: { type: 'txt', path: path }, name: path });
      return;
    }
    if (v === 'articles') {
      var paths = ($('bk-im-paths').value || '').split(/[,，]/).map(function (x) { return x.trim(); }).filter(Boolean);
      if (!paths.length) { bkImErr('填至少一个文章路径'); return; }
      bkDoImport({ src: 'articles', slug: bkSlug(paths[0].replace(/\.[^.]+$/, '')), source: { type: 'articles', paths: paths }, name: paths[0] });
      return;
    }
    var session = ($('bk-im-session').value || '').trim();
    if (!session) { bkImErr('填创作工坊会话的 slug'); return; }
    bkDoImport({ src: 'compose', slug: session, source: { type: 'compose', session: session }, name: session });
  });
}
function bkImErr(t) {
  var e = $('bk-im-err');
  e.textContent = t;
  e.hidden = false;
}
async function bkDoImport(payload) {
  var go = $('bk-im-go');
  var err = $('bk-im-err');
  err.hidden = true;
  go.disabled = true;
  go.textContent = '导入中…';
  try {
    var body = { confirm: true, slug: payload.slug, source: payload.source };
    var r = await postJSON('/api/book/import', body);
    if (r && r.job_id) {
      toast('已入队（进度见右上任务中心）', OK);
      var j = await waitForJob(r.job_id);
      if (j.status === 'failed') throw new Error(j.error || '导入失败');
      bkCloseDlg();
      BK.list = null;
      var res = j.result || {};
      toast('导入完成：' + Number(res.chapters || 0) + ' 章' + (res.warned ? '（部分未识别章节结构，按 5000 字切块）' : ''), OK);
      var slug = res.slug || r.slug || payload.slug || '';
      location.hash = slug ? 'book?slug=' + encodeURIComponent(slug) : '#book';
      void bkLoadShelf(true);
      return;
    }
    bkCloseDlg();
    BK.list = null;
    toast('导入完成：' + Number((r && r.chapters) || 0) + ' 章', OK);
    location.hash = r && r.slug ? 'book?slug=' + encodeURIComponent(r.slug) : '#book';
    void bkLoadShelf(true);
  } catch (e2) {
    go.disabled = false;
    go.textContent = '开始导入';
    bkImErr(e2.message || '导入失败');
  }
}
// ── 对话框 3：编译成书（预检三态行；04 §4.5 #3） ──
async function bkDlgCompile() {
  if (!BK.slug) return;
  BK.lastFocus = document.activeElement;
  var dlg = bkOpenDlg('<h2 id="bk-dlg-title">编译成书</h2>'
    + '<div class="bk-field"><label for="bk-cf-profile">输出格式</label><select class="input" id="bk-cf-profile" disabled></select>'
    + '<p class="hint">格式是一套编译配置档案：标题模板、段间距、要不要卷标。</p></div>'
    + '<div id="bk-cf-checks"><p class="hint" id="bk-cf-state">正在读预检…</p></div>'
    + '<div id="bk-prov-host"></div>'
    + '<div class="bk-dlg-foot"><button class="btn" id="bk-prov-btn" type="button">查血统</button><button class="btn" id="bk-cf-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-cf-go" type="button" disabled>开始编译</button></div>');
  on2('bk-cf-cancel', bkCloseDlg);
  on2('bk-prov-btn', function () {
    var host = $('bk-prov-host');
    if (!host || !BK.slug) return;
    var v = window.__msDist && window.__msDist.views;
    if (!v || !v.loadD1Panels) {
      host.textContent = '血统面板尚未就绪';
      return;
    }
    var ticket = (host._pt = (host._pt || 0) + 1);
    v.loadD1Panels().then(function (p) { return p.loadProvenanceCard(); }).then(function (mod) {
      if (ticket !== host._pt || !host.isConnected) return;
      if (host._ph && host._ph.destroy) host._ph.destroy();
      host._ph = mod.mountProvenanceCard(host, { targetType: 'book', target: BK.slug });
    }).catch(function (err) {
      host.textContent = '血统面板装载失败：' + ((err && err.message) || '未知错误');
    });
  });
  var profiles = null;
  var issues = null;
  try {
    var d = await getJSON('/api/book?slug=' + encodeURIComponent(BK.slug));
    profiles = (d.book && d.book.compile_profiles) || {};
    issues = (d.preflight && d.preflight.compile) || [];
  } catch (err) {
    $('bk-cf-state').textContent = '预检读取失败：' + (err.message || '服务未响应');
    return;
  }
  var sel = $('bk-cf-profile');
  var keys = Object.keys(profiles);
  if (!keys.length) keys = ['epub3', 'txt-qidian'];
  keys.forEach(function (k) {
    var o = document.createElement('option');
    o.value = k;
    o.textContent = profiles[k] || k;
    sel.appendChild(o);
  });
  sel.disabled = false;
  var box = $('bk-cf-checks');
  box.innerHTML = '';
  var blocked = false;
  (issues || []).forEach(function (it) {
    var lvl = it.level === 'error' ? 'error' : (it.level === 'ok' ? 'ok' : 'warn');
    if (lvl === 'error') blocked = true;
    box.insertAdjacentHTML('beforeend', bkCheckRow(lvl, it.msg || it.code || '检查项', it.detail || ''));
  });
  if (!(issues || []).length) box.insertAdjacentHTML('beforeend', bkCheckRow('ok', '预检通过', '没有发现会阻塞编译的问题。'));
  // C1 已落地（契约 §3.29）：点击 → POST /api/book/compile → job book_compile →
  // 产物路径提示（04 §十四偏离记录 #1 的 F1 补回项）。
  var go = $('bk-cf-go');
  go.disabled = blocked;
  go.title = blocked ? '预检有阻塞项，先处理再编译' : '';
  on2('bk-cf-go', function () {
    go.disabled = true;
    go.textContent = '编译中…';
    postJSON('/api/book/compile', { confirm: true, slug: BK.slug, profile: sel.value }).then(function (r) {
      return waitForJob(r.job_id);
    }).then(function (j) {
      go.disabled = !blocked;
      go.textContent = '开始编译';
      if (j.status === 'failed') { toast('编译失败：' + (j.error || '预检有阻塞项'), ER); return; }
      var res = j.result || {};
      toast('编译完成：' + esc(res.output || '产物') + '（' + Number(res.units || 0) + ' 章 · '
        + Number(res.bytes || 0).toLocaleString('zh-CN') + ' 字节）', OK);
      bkCloseDlg();
    }).catch(function (err) {
      go.disabled = !blocked;
      go.textContent = '开始编译';
      toast('编译失败：' + (err.message || '服务未响应'), ER);
    });
  });
  void dlg;
}
// ── 写作台进入 / 抽屉同步 ──
function bkDeskSkeleton() {
  var t = $('bk-tree');
  if (t) t.innerHTML = '<div class="bk-tree-head"><div class="skel"><div class="skel-line w70"></div><div class="skel-line w90"></div></div></div>'
    + '<div class="bk-tree-scroll">' + skelRows(6) + '</div>';
  var e = $('bk-editor');
  if (e) e.innerHTML = '<div style="flex:1;margin:var(--space-md);border-radius:var(--radius-btn);background:var(--paper-2)" aria-hidden="true"></div>';
  var p = $('bk-panel');
  if (p) p.innerHTML = '<div style="padding:var(--space-md)">' + skelRows(3) + '</div>';
}
function bkSyncPanels() {
  var body = $('bk-desk-body'), panel = $('bk-panel'), tg = $('bk-panel-toggle');
  if (!body || !panel) return;
  var drawer = !!(window.matchMedia && matchMedia('(max-width:1280px)').matches);
  var open = body.classList.contains('bk-panel-open');
  if (drawer) {
    panel.classList.toggle('bk-open', open);
    panel.classList.remove('bk-collapsed');
    // 收起时不可聚焦、读屏不可达（04 §4.1）；跨断点由 resize 监听同步
    if (open) panel.removeAttribute('inert'); else panel.setAttribute('inert', '');
    if (tg) tg.setAttribute('aria-pressed', open ? 'true' : 'false');
  } else {
    panel.classList.remove('bk-open');
    var off = body.classList.contains('bk-panel-off');
    panel.classList.toggle('bk-collapsed', off);
    if (off) panel.setAttribute('inert', ''); else panel.removeAttribute('inert');
  }
  if (tg) tg.hidden = !drawer;
}
async function bkEnterDesk(r) {
  BK.slug = r.slug;
  BK.route = r;
  $('bk-shelf').hidden = true;
  $('bk-desk').hidden = false;
  $('bk-compile-btn').hidden = false;
  $('bk-crumb').innerHTML = '';
  bkDeskSkeleton();
  bkSyncPanels();
  var d = window.__msDist;
  if (!d || !d.loadBookDesk) {
    bkMsg('写作台模块尚未就绪（前端产物未构建）', 'err', { label: '重试', run: function () { void bkEnterDesk(r); } });
    return;
  }
  d.loadBookDesk().then(function (mod) {
    return mod.mountBookDesk({
      route: { slug: r.slug, node: r.node || undefined, scene: r.scene || undefined, tab: r.tab || 'scene' },
      hosts: bkHosts(),
      onRoute: bkOnRoute,
      msg: bkMsg,
    });
  }).then(function (h) {
    if (BK.slug !== r.slug) { h.destroy(); return; } // 等待期间已换书：直接丢弃
    BK.handle = h;
    BK.slugFor = r.slug;
  }).catch(function (err) {
    if (window.console && console.error) console.error('loadBookDesk:', err);
    bkMsg('写作台模块装载失败（' + ((err && err.message) || err) + '）', 'err', { label: '重试', run: function () { void bkEnterDesk(r); } });
  });
}
// 离开 #book（或换书）：尽力保存；失败/409 未决时块内已写草稿（04 §4.3）
function bkFlushOnHash() {
  var info = routeInfo();
  var leaving = info.name !== 'book';
  var slugNow = info.name === 'book' ? (info.params.get('slug') || '') : '';
  var slugChanged = !!(BK.slug && slugNow && slugNow !== BK.slug);
  if (!(leaving || slugChanged)) return;
  var h = BK.handle;
  BK.handle = null;
  if (h) {
    h.flushSave().then(function (ok) {
      h.destroy();
      if (!ok) toast('这一章的修改已存为草稿，回到该章可恢复', WN);
    });
  }
  if (leaving) BK.slug = '';
}
function bkBindOnce() {
  if (BK.bound) return;
  BK.bound = true;
  on2('bk-back', function () { location.hash = '#book'; });
  on2('bk-compile-btn', function () { void bkDlgCompile(); });
  on2('bk-tree-toggle', function () {
    var b = $('bk-desk-body');
    if (!b) return;
    b.classList.toggle('bk-tree-off');
    var off = b.classList.contains('bk-tree-off');
    $('bk-tree-toggle').setAttribute('aria-pressed', off ? 'true' : 'false');
    var col = $('bk-tree');
    if (off) col.setAttribute('inert', ''); else col.removeAttribute('inert');
  });
  on2('bk-panel-toggle', function () {
    var b = $('bk-desk-body');
    if (!b) return;
    b.classList.toggle('bk-panel-open');
    bkSyncPanels();
  });
  if (window.matchMedia) {
    var mq = matchMedia('(max-width:1280px)');
    var l = function () { bkSyncPanels(); };
    if (mq.addEventListener) mq.addEventListener('change', l); else mq.addListener(l);
  }
  window.addEventListener('hashchange', bkFlushOnHash);
}
VAPI.book = {
  enter: async function (route) {
    bkBindOnce();
    var r = bkParseRoute(route.params);
    if (!r) {
      // 书架态（#book 无 slug）
      BK.slug = '';
      BK.route = null;
      var desk = $('bk-desk');
      if (desk) desk.hidden = true;
      var cb = $('bk-compile-btn');
      if (cb) cb.hidden = true;
      var sh = $('bk-shelf');
      if (sh) sh.hidden = false;
      await bkLoadShelf(false);
      return;
    }
    await bkEnterDesk(r);
  },
};
// @endview
