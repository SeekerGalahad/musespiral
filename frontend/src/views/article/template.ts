/**
 * `#article` 视图 DOM 骨架（自 ui.views/article.html 内层逐字节迁出）。
 */
export const ARTICLE_VIEW_HTML = `
<a class="back-link" href="#publish" id="back-link"><span data-icon="arrow-left"></span>返回发布中心</a>
<div class="detail-head">
<h1 class="detail-title" id="detail-title">加载中…</h1>
<div class="detail-meta" id="detail-meta"></div>
<button class="btn" id="mark-reviewed-btn" hidden><span data-icon="check"></span>标记已审</button>
<button class="btn" id="tts-btn" title="把正文朗读成 MP3（edge-tts 微软免费端点，零 API key）">🔊 朗读</button>
<button class="btn btn-ghost wb-toggle" id="wb-toggle-left" type="button" aria-pressed="true" title="折叠/展开左栏（大纲/素材）">左栏</button>
<button class="btn btn-ghost wb-toggle" id="wb-toggle-right" type="button" aria-pressed="true" title="折叠/展开右栏（检视器）">右栏</button>
</div>
<div class="tts-bar" id="tts-bar" hidden>
<audio id="tts-audio" controls preload="none" aria-label="文章朗读音频"></audio>
<span class="tts-note" id="tts-note"></span>
<button class="btn btn-ghost" id="tts-close" type="button" aria-label="收起朗读栏">✕</button>
</div>
<div class="wb-grid" id="wb-grid">
<aside class="wb-left" id="wb-left" aria-label="文章导航与素材">
<div class="wb-ltabs" role="tablist">
<button class="tab is-active" data-wb-left="outline" role="tab" aria-selected="true" type="button">大纲</button>
<button class="tab" data-wb-left="materials" role="tab" aria-selected="false" type="button">素材</button>
</div>
<div class="wb-lpane" id="wb-left-outline"></div>
<div class="wb-lpane" id="wb-left-materials" hidden>
<input class="input" id="wb-mat-q" placeholder="搜索素材库…" aria-label="搜索素材库">
<div id="wb-mat-list" class="wb-mat-list"><p class="action-hint">输入关键词快速插入素材引用。</p></div>
</div>
</aside>
<div class="wb-center" id="wb-center">
<div id="ed-draft-banner" hidden></div>
<div class="tab-panel wb-center-edit" id="panel-edit" data-panel="edit">
<div class="edit-layout">
<div class="ed-col">
<div class="edit-stage">
<pre id="edit-gutter"></pre>
<div class="ed-stack" id="ed-stack">
<pre id="edit-hl" aria-hidden="true"></pre>
<textarea id="edit-area" wrap="off" spellcheck="false" aria-label="Markdown 正文编辑器"></textarea>
<div id="ed-cm6-host" hidden></div>
<div class="annot-bubble" id="annot-bubble" hidden>
<div class="ab-title"><span data-icon="comment"></span>添加批注 <span class="muted" id="ab-lines"></span></div>
<input id="annot-input" class="input" placeholder="批注意见…" aria-label="批注内容">
<div class="ab-row"><button class="btn" id="annot-cancel" type="button">取消</button><button class="btn btn-primary" id="annot-ok" type="button">添加批注</button></div>
</div>
</div>
</div>
<div class="ed-status">
<span>字数 <b id="ed-chars">0</b></span>
<span id="ed-saved">未保存</span>
<span class="st-ai">AI 档案 <b id="ed-ai">…</b></span>
<button class="btn btn-ghost" id="ed-cm6-btn" type="button" title="切换 CodeMirror 6 现代编辑器" style="margin-left:auto">CM6</button>
<button class="btn btn-primary" id="edit-save-btn" title="⌘S / Ctrl+S"><span data-icon="check"></span>保存正文</button>
</div>
</div>
</div>
</div>
</div>
<div class="wb-resizer" id="wb-resizer" role="separator" aria-orientation="vertical" aria-label="调整右栏宽度" tabindex="0"></div>
<aside class="wb-right" id="wb-right" aria-label="文章检视器">
<div class="tabs wb-rtabs" id="detail-tabs" role="tablist" aria-label="文章详情分区">
<button class="tab wb-tab-edit" data-tab="edit" role="tab" aria-selected="false" title="聚焦编辑器"><span data-icon="edit"></span>编辑</button>
<button class="tab is-active" data-tab="preview" role="tab" aria-selected="true"><span data-icon="eye"></span>预览</button>
<button class="tab" data-tab="checks" role="tab" aria-selected="false"><span data-icon="check"></span>检查</button>
<button class="tab" data-tab="diff" role="tab" aria-selected="false"><span data-icon="edit"></span>Diff</button>
<button class="tab" data-tab="review" role="tab" aria-selected="false"><span data-icon="file"></span>对照</button>
<button class="tab" data-tab="variants" role="tab" aria-selected="false"><span data-icon="star"></span>平台适配</button>
<button class="tab" data-tab="versions" role="tab" aria-selected="false"><span data-icon="clock"></span>版本历史</button>
<button class="tab" data-tab="editorial" role="tab" aria-selected="false">编审</button>
<button class="tab" data-tab="multimodal" role="tab" aria-selected="false">多模态</button>
<button class="tab" data-tab="actions" role="tab" aria-selected="false"><span data-icon="settings"></span>操作<span class="tab-gap" id="actions-gap" hidden>0</span></button>
</div>
<div class="wb-rbody" id="wb-rbody">
<div class="tab-panel" id="panel-preview" data-panel="preview">
<div class="wb-pv-sw">
<button class="btn is-active" type="button" data-pv-mode="live">实时 Markdown</button>
<button class="btn" type="button" data-pv-mode="render">微信渲染</button>
</div>
<div class="pv-stage" id="wb-pv-live"><iframe id="live-frame" title="实时预览"></iframe></div>
<div class="preview-stage" id="preview-stage" hidden>
<iframe class="preview-frame" id="preview-frame" title="渲染预览"></iframe>
</div>
<div class="empty" id="preview-empty" hidden>
<div class="empty-icon" data-icon="eye"></div>
<div class="empty-title">暂不可渲染</div>
<div class="empty-text">解析或渲染失败，先运行 musespiral check 排查。</div>
</div>
</div>
<div class="tab-panel" id="panel-checks" data-panel="checks" hidden>
<div class="check-summary" id="check-summary"></div>
<div class="check-list" id="check-list"></div>
</div>
<div class="tab-panel" id="wb-pane-diff" data-panel="diff" hidden>
<div id="art-diff-stage"><p class="action-hint">暂无进行中的 Diff 审校。可在「操作」面板发起批注改写或质量环修复的逐块审校。</p></div>
<div class="annot-side" id="annot-side">
<p class="action-title" id="annot-title">批注（0）</p>
<div class="action-row" style="margin-bottom:10px">
<button class="btn" id="edit-annotate-toggle">批注栏：开</button>
<button class="btn" id="edit-annotate-ai"><span data-icon="edit"></span>按批注 AI 修改</button>
</div>
<div id="annot-list"></div>
</div>
</div>
<div class="tab-panel" id="panel-review" data-panel="review" hidden>
<div id="review-stage"></div>
<div class="empty" id="review-empty" hidden>
<div class="empty-icon" data-icon="file"></div>
<div class="empty-title">无配对笔记</div>
<div class="empty-text">没有配对原笔记。用 musespiral review 生成对照后刷新。</div>
</div>
</div>
<div class="tab-panel" id="panel-variants" data-panel="variants" hidden>
<div class="vgrid" id="variant-grid"></div>
<div style="margin-top:var(--space-md)"><button class="btn btn-primary" id="variants-batch-btn"><span data-icon="arrow-right"></span>四平台一键生成变体</button></div>
</div>
<div class="tab-panel" id="panel-versions" data-panel="versions" hidden>
<div class="ver-bar">
<label class="field">旧版 <select class="input" id="ver-a" aria-label="对比旧版"></select></label>
<label class="field">新版 <select class="input" id="ver-b" aria-label="对比新版"></select></label>
<button class="btn btn-primary" id="ver-diff-btn">对比</button>
</div>
<p class="action-hint" id="ver-note">版本池由每次保存自动留档（滚动保留 5 份，MUSESPIRAL_BAK_KEEP 可调）。选两版对比；diff 底部可按版恢复（恢复可再恢复）。</p>
<div id="ver-stage"></div>
</div>
<div class="tab-panel" id="panel-editorial" data-panel="editorial" hidden></div>
<div class="tab-panel" id="panel-multimodal" data-panel="multimodal" hidden></div>
<div class="tab-panel" id="panel-actions" data-panel="actions" hidden>
<div class="action-group"><h3 class="action-title">一键到物料</h3><button class="btn btn-primary" id="pipe-run">一键到物料</button><div id="pipe-progress"></div></div>
<div class="action-group">
<h3 class="action-title">生成平台变体</h3>
<p class="action-hint">adapt · 同目录生成 &lt;stem&gt;.&lt;平台&gt;.md 变体；同名已存在拒绝覆盖。</p>
<div class="action-buttons" id="adapt-buttons"></div>
<button class="btn" id="batch-btn"><span data-icon="arrow-right"></span>四平台一键生成变体</button>
</div>
<div class="action-group">
<h3 class="action-title">生成物料包</h3>
<p class="action-hint">pack · 生成 README / payload / checks / cover 四件套；视频文章在 视频号/抖音/小红书 追加 video.mp4 + poster.jpg + meta.json（章节时间点）——包内 README 明写「导出后人工上传」（这些平台无公开草稿 API，绝不自动发布）。</p>
<div class="action-row">
<label class="field">平台 <select id="pack-platform"></select></label>
<label class="field">变体 <select id="pack-variant"></select></label>
<button class="btn" id="pack-btn">生成物料包</button>
</div>
</div>
<div class="action-group">
<h3 class="action-title">创建草稿</h3>
<p class="action-hint">publish · 仅创建草稿，绝不提交发表；需已配置凭证与封面。</p>
<button class="btn btn-primary" id="publish-btn"><span data-icon="plus"></span>创建草稿</button>
</div>
<div class="action-group">
<h3 class="action-title">质量循环</h3>
<p class="action-hint">check → AI 修复 → 再 check；修复稿写 .quality_fix.md 预览（绝不覆盖原文），人工确认后手动替换。frontmatter/文件级问题 AI 修不了，会如实留在报告里。</p>
<div class="action-row">
<button class="btn" id="ql-btn"><span data-icon="refresh"></span>运行质量循环</button>
<label class="field">最大轮数 <select id="ql-rounds" aria-label="质量循环最大轮数"><option value="1">1 轮</option><option value="2">2 轮</option><option value="3" selected>3 轮</option><option value="4">4 轮</option><option value="5">5 轮</option></select></label>
</div>
<div id="ql-result" role="status" aria-live="polite"></div>
</div>
<div class="action-group">
<h3 class="action-title">A/B 标题</h3>
<p class="action-hint">AI 三风格候选（问题式/数字式/情感式）本地预览三选一；应用写回 frontmatter.title（旧版入版本池）。不接微信 A/B 测试 API。</p>
<button class="btn" id="ab-btn"><span data-icon="star"></span>生成 A/B 标题候选</button>
<div id="ab-result" role="status" aria-live="polite"></div>
</div>
</div>
</div>
</aside>
</div>
`;
