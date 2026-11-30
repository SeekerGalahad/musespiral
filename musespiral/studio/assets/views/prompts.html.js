document.getElementById('view-prompts').innerHTML=`
<div class="view-head">
<div>
<h1 class="view-title">提示词</h1>
<p class="view-sub" id="pm-sub">把一个好写法存下来，下次改两个词就能用。</p>
</div>
<div class="action-row">
<button class="btn btn-ghost" type="button" id="pm-import">导入</button>
<button class="btn btn-ghost" type="button" id="pm-export">导出</button>
<button class="btn btn-primary" type="button" id="pm-new"><span data-icon="plus"></span>新建提示词</button>
</div>
</div>
<div class="pm-layout">
<div class="action-group pm-pane">
<div class="action-row"><h3 class="action-title">全部提示词</h3></div>
<div class="pm-pick" id="pm-pick" hidden role="status"><span></span><button class="btn btn-ghost" type="button" id="pm-pick-x">退出挑选</button></div>
<div class="field pm-search"><label for="pm-q">搜索</label><input class="input" id="pm-q" type="search" placeholder="标题、正文、标签" autocomplete="off"></div>
<div class="chips" role="group" aria-label="类型筛选" id="pm-kinds">
<button class="chip" type="button" data-kind="all" aria-pressed="true">全部</button>
<button class="chip" type="button" data-kind="image" aria-pressed="false">图像</button>
<button class="chip" type="button" aria-pressed="false" disabled title="视频生成接入后开放">视频</button>
<button class="chip" type="button" id="pm-star-chip" aria-pressed="false"><span data-icon="star"></span>常用</button>
</div>
<div class="pm-list" id="pm-list" aria-live="polite"></div>
<div class="pm-tags" id="pm-tags"></div>
</div>
<div class="action-group pm-editor" id="pm-editor">
<div class="action-row"><h3 class="action-title">编辑</h3><span class="badge" id="pm-kind" hidden></span></div>
<div id="pm-ebody"></div>
<div class="tabs" role="tablist" aria-label="提示词详情" id="pm-tabs" hidden>
<button class="tab is-active" role="tab" id="pm-tb-ver" aria-selected="true" aria-controls="pm-tp-ver" tabindex="0">版本 <span id="pm-ver-n"></span></button>
<button class="tab" role="tab" id="pm-tb-use" aria-selected="false" aria-controls="pm-tp-use" tabindex="-1">用法</button>
</div>
<div class="pm-tabp" id="pm-tp-ver" role="tabpanel" aria-labelledby="pm-tb-ver" hidden></div>
<div class="pm-tabp" id="pm-tp-use" role="tabpanel" aria-labelledby="pm-tb-use" hidden></div>
</div>
<div class="pm-aside">
<div class="action-group pm-use" id="pm-use">
<div class="action-row"><h3 class="action-title">使用：生成预览</h3><span class="pm-model" id="pm-use-model"></span></div>
<div id="pm-use-body"></div>
</div>
<div class="action-group pm-ai" id="pm-ai">
<div class="action-row"><h3 class="action-title">AI 起草</h3></div>
<div class="chips" role="group" aria-label="起草方式" id="pm-ai-mode">
<button class="chip" type="button" data-mode="compose" aria-pressed="true">从想法起草</button>
<button class="chip" type="button" data-mode="refine" aria-pressed="false">打磨当前提示词</button>
</div>
<div class="pm-f"><label for="pm-ai-in" id="pm-ai-lbl">一句话想法</label><textarea class="input" id="pm-ai-in" rows="3"></textarea></div>
<div class="pm-ai-bar"><label for="pm-ai-lang">输出语言</label><select class="input" id="pm-ai-lang"><option value="zh">中文</option><option value="en">English</option></select><button class="btn" type="button" id="pm-ai-go">起草</button></div>
<p class="pm-busy" id="pm-ai-status" role="status"></p>
<p class="pm-err" id="pm-ai-alert" role="alert" hidden></p>
<div id="pm-ai-out"></div>
<p class="action-hint pm-ai-note">采纳只是放进编辑器，点「保存为新版本」才会入库。</p>
</div>
</div>
</div>
<div class="modal-overlay" id="pm-imp-dlg" hidden>
<div class="modal" role="dialog" aria-modal="true" aria-labelledby="pm-imp-title">
<h3 class="modal-title" id="pm-imp-title">导入提示词</h3>
<input class="input" id="pm-imp-file" type="file" accept="application/json,.json">
<p class="modal-message" id="pm-imp-state" role="status"></p>
<div class="modal-actions">
<button class="btn btn-secondary" id="pm-imp-cancel">取消</button>
<button class="btn btn-primary" id="pm-imp-go">导入</button>
</div>
</div>
</div>
`;
