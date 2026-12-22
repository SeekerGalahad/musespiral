/**
 * `#design` 视图骨架模板（逐字节保留原 ui.views/design.html 的全部 DOM id/class）。
 */
export const DESIGN_VIEW_HTML = `<div class="amb amb-design"></div>
<div class="view-head"><div>
<h1 class="view-title">视觉编辑</h1>
</div>
<div class="action-row">
<input class="input" id="dv-art-filter" type="search" placeholder="搜文章…" style="width:100px" aria-label="搜索文章" list="dv-art-list"><datalist id="dv-art-list"></datalist><select id="dv-art" class="input" aria-label="选择文章"></select>
<button class="btn" id="dv-load-btn">载入</button>
<span class="dv-dirty" id="dv-dirty" hidden>●</span>
<button class="btn" id="dv-save-btn" disabled>存稿</button>
<button class="btn btn-primary" id="dv-export-btn" disabled>导出 PNG</button>
</div></div>
<div class="dv-layout">
<aside class="dv-side">
<div class="dv-grp"><div class="dv-cap">模板</div><div class="dv-tpls" id="dv-tpls" aria-label="模板横条"></div></div>
<div class="dv-grp"><div class="dv-cap">规格</div><div class="chips" id="dv-specs"><button class="chip" data-dspec="xhs-3x4">3:4</button><button class="chip" data-dspec="xhs-4x5">4:5</button><button class="chip" data-dspec="square">1:1</button></div></div>
<div class="dv-grp"><div class="dv-cap">图层</div><div class="dv-layers" id="dv-layers" aria-label="图层列表"></div><div class="action-row"><button class="btn" id="dv-fwd" disabled>上移</button><button class="btn" id="dv-bwd" disabled>下移</button></div><p class="dv-hint">拖拽行调层级；👁 显隐 🔒 锁定（B2）</p></div>
<span class="undo-hud" id="dv-undo" hidden></span>
</aside>
<div class="dv-stage-wrap" id="dv-wrap">
<div class="dv-skel" id="dv-skel" hidden></div>
<div class="empty" id="dv-empty" hidden><div class="empty-icon" data-icon="image"></div><div class="empty-title">未载入设计稿</div><div class="empty-text">在右上选一篇文章点「载入」；没有现成稿会按当前规格生成缺省稿，可直接编辑后存稿。</div><button class="btn btn-primary empty-action" id="dv-empty-load">载入选中文章</button></div>
<div class="dv-stage" id="dv-stage" hidden></div>
<input id="dv-tin" class="dv-tin" hidden aria-label="行内编辑文本">
</div>
<aside class="dv-props" id="dv-props">
<div class="dv-grp" id="dv-prop-el" hidden></div>
<div class="dv-grp"><div class="dv-cap">背景</div><div class="chips" id="dv-bgt"><button class="chip" data-dbgt="solid">纯色</button><button class="chip" data-dbgt="linear">渐变</button><button class="chip" data-dbgt="radial">径向</button><button class="chip" data-dbgt="pattern">纹样</button><button class="chip" data-dbgt="image">图片</button></div><div id="dv-bg-params" class="dv-bg-params"></div><div class="dv-cap">背景色槽</div><div class="chips dv-colors" id="dv-colors"></div><p class="dv-hint">仅主题色槽，禁任意色值（F72-T2）</p></div>
<div class="dv-grp"><div class="dv-cap">排版</div><div class="chips" id="dv-fs"><button class="chip" data-dfs="S">S</button><button class="chip" data-dfs="M">M</button><button class="chip" data-dfs="L">L</button></div><div class="chips" id="dv-al"><button class="chip" data-dal="left">左</button><button class="chip" data-dal="center">中</button><button class="chip" data-dal="right">右</button></div></div>
</aside>
</div>
<div class="modal-overlay" id="dv-sw" hidden><div class="modal"><h3 class="modal-title">切换规格</h3><p class="modal-message">有未存修改：先存稿保留，或丢弃后切换。</p><div class="modal-actions"><button class="btn btn-secondary" id="dv-sw-cancel">取消</button><button class="btn btn-danger" id="dv-sw-drop">丢弃</button><button class="btn btn-primary" id="dv-sw-save">先存稿</button></div></div></div>
<div class="modal-overlay" id="dv-ex" hidden><div class="modal"><h3 class="modal-title">导出 PNG</h3><div class="chips" id="dv-ex-specs"><button class="chip is-active" data-exspec="cur">当前</button><button class="chip" data-exspec="all">全部三规格</button></div><div class="chips" id="dv-ex-route"><button class="chip" data-exroute="a" title="浏览器直接下载 PNG（下载目录）">A 前端即存</button><button class="chip is-active" data-exroute="b" title="服务端导出到文章 .design/ 目录（产物可寻，封面桥可复用）">B 后端任务</button></div><div class="modal-actions"><button class="btn btn-secondary" id="dv-ex-cancel">取消</button><button class="btn btn-primary" id="dv-ex-go">开始导出</button></div></div></div>
<div class="modal-overlay" id="dv-pick" hidden><div class="modal dv-pick-modal"><h3 class="modal-title">从素材库选图</h3><div id="dv-pick-grid" class="dv-pick-grid"></div><div class="modal-actions"><label class="btn btn-secondary dv-pick-up" for="dv-pick-file">上传本机图</label><input type="file" id="dv-pick-file" accept="image/png,image/jpeg,image/webp,image/gif" hidden><button class="btn" id="dv-pick-gen">✨ AI 生图</button><button class="btn" id="dv-pick-cancel">取消</button></div></div></div>`;
