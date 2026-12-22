/**
 * `#book` 书稿视图骨架 HTML（自 ui.views/book.html 内层逐字节迁入）。
 */
export const BOOK_VIEW_HTML = `<div id="bk-shelf" class="bk-shelf" aria-label="书架"></div>
<div id="bk-desk" class="bk-desk" hidden>
<header class="bk-desk-head" id="bk-desk-head">
<button class="btn btn-ghost" id="bk-back" type="button">← 书架</button>
<div class="bk-crumb" id="bk-crumb"></div>
<div class="bk-desk-actions">
<button class="btn btn-ghost bk-panel-toggle" id="bk-panel-toggle" type="button" aria-pressed="false" aria-label="展开或收起侧栏">侧栏</button>
<button class="btn btn-ghost btn-icon" id="bk-tree-toggle" type="button" aria-pressed="false" aria-label="折叠或展开书稿树"><span data-icon="panel-left"></span></button>
<button class="btn btn-ghost btn-sm" id="bk-zen-toggle" type="button" aria-pressed="false" title="专注码字（收起左右栏）" aria-label="专注码字">专注</button>
<button class="btn btn-ghost btn-sm" id="bk-aside-toggle" type="button" aria-pressed="false" title="收起或展开右侧面板" aria-label="收起或展开右侧面板">右栏</button>
<button class="btn" id="bk-finalize-btn" type="button" hidden>定稿</button>
<button class="btn" id="bk-reopen-btn" type="button" hidden>重开</button>
<button class="btn" id="bk-compile-btn" type="button" hidden>编译</button>
<button class="btn" id="bk-plot-matrix" type="button" aria-label="打开情节矩阵">情节矩阵</button>
</div>
</header>
<div class="bk-desk-msg" id="bk-msg" role="status" data-k=""></div>
<div class="bk-desk-body" id="bk-desk-body">
<section class="bk-col-tree" id="bk-tree" aria-label="书稿结构"></section>
<section class="bk-col-editor" id="bk-editor" aria-label="正文"></section>
<section class="bk-col-panel" id="bk-panel" aria-label="场景与设定"></section>
</div>
</div>
<div class="bk-dlg-host" id="bk-dlg-host"></div>`;
