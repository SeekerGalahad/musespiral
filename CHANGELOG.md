# Changelog

## [Unreleased]

## [0.7.2] - 2026-12-01

**Studio 预览与渲染五项修复。** 修复素材抽屉、封面生成、中文/括号路径资源、Live Preview 引用块换行及文章预览宽度溢出问题。全量测试 4,198 passed。

### Fixed
- **素材库预览抽屉布局与 frontmatter 剥离**：`payload.py` `_materials_render` 通过 `_split_head_body` 剥离 YAML frontmatter（不再将分隔线 `---` 误渲染为巨大 Setext `<h2>`）；`material.css` 优化 `#mat-drawer` 滑出宽度与 `.mat-mdframe` 高度（`58vh`/`420px`）及窄屏回退。
- **URL 编码资源路径解析**：`assets.py` `_asset_url` 与 `_media_url` 在磁盘解析前执行 `unquote(raw)`，修复中文或含特殊字符路径的图片无法加载问题。
- **文章渲染图片居中与防溢出**：`renderer.py` 对段落/列表/引用内的图片统一走 `_inline_image`，并在 `_wrap_document` 注入 `img{max-width:100%;height:auto}`；`platforms/wechat.py` 新增 `_html_to_plain` 在提取摘要前剥离 `<style>...</style>`，避免样式文本渗入公众号 digest。
- **封面副标题过滤 HTML 与纯图段落**：`cover.py` `_title_and_hook` 剥离 HTML 标签并跳过仅含图片的段落，防止 `<img ...>` 原始标签写入 SVG 封面副标题。
- **编辑器 Live Preview 与详情页布局**：`ui.js` `mdToHtml` 引用块改为 `q.map(esc).join('<br>')` 保留换行；`article.css` 固定 `#detail-tabs`、设置 `.pv-stage` `min-width:380px` 及 `max-width:1480px` 下 `.edit-layout` 自动换行。

## [0.7.1] - 2026-12-01

**硅基流动文生图传输层修复 + 真实出图实测通过。** 0.7.0 带出的媒体生成只在假响应上验过，对硅基流动从未可用；本次按官方 OpenAPI 逐项核实重写传输层，并用真 key 走通完整链路（Z-Image-Turbo / 768×1024，12.8 秒出图，成图符合提示词）。全量测试 4,190 passed。

### Fixed
- **硅基流动图像接口七处不兼容**：尺寸字段改为 `image_size`（按模型家族折算，FLUX.1 系列必填）、不再发 `n` / `response_format`、响应同时认 `images[].url` 与 `data[].b64_json|url`、模型名归一为带厂商前缀的完整 ID、各家族尺寸词汇表（Qwen-Image 1328×1328 系、Z-Image 512×512 系、FLUX.2 等）、方言表按「整串或最后一段」匹配带前缀的模型 ID、新增国际站预设 `siliconflow-intl`（两站 key 不通用，此前国际站 key 根本配不进来）。此前照搬 OpenAI 形状：FLUX.1 缺 `image_size` 直接 400，`image_size` 有默认值的模型则**先扣费生成、再在解析响应时失败**。
- **生成超时 120s → 180s**：实测硅基流动网关约 121 秒才回自己的 504（`Model service timeout`），客户端早一秒抢跑会把服务端的明确报错换成含糊的 `TimeoutError`，看起来像本机网络问题。
- **采纳幂等指纹计入 `generated_at`**（秒级时间键）：同一张图跨秒再次采纳会被当成另一张素材，内容寻址去重名存实亡（两处测试因此随时钟偶发失败）；指纹改为「时间键置空后的标注字节」，去重命中时也不再覆盖既有文件（避免磁盘字节与既有行的 `meta.sha256` 对不上）。
- CI（Python 3.10）：`tomllib`（3.11 才进标准库）的使用点改为如实跳过——`package-data` 声明核对在 3.10 矩阵上 skip，文件存在性核对在任何版本都跑。
- CI：缺 playwright 的环境里 `browser` 标记的用例现在自动跳过而不是失败（规则此前只写在标记说明里，未落实成钩子；Release/CI 工作流自 0.6.0 起因此常红）。pytest 9 起函数内的 `importorskip` 会直接报错，用例不必再各自设防。

### Changed
- `media config --provider` 支持 `siliconflow|siliconflow-intl|dashscope`，帮助文本说明两站 key 不通用；未配置时的引导文案同步。

## [0.7.0] - 2026-12-01

提示词中心：Studio 新增「提示词」视图，把图像提示词当资产管理——版本、变量、AI 起草、导入导出与起步模板。自 0.6.0 起在专属分支分五个阶段实施，每阶段经独立评审与第三方复核，全量测试 4,146 passed。

### Added
- **提示词库**：一条提示词一条记录（`~/.musespiral/media_prompts.d/<id>.json`），列表 / 搜索 / 类型与标签筛选 / 常用星标；每次保存追加一版（上限 50 版，超出时最旧一版出列并提示），版本页可看两版差异、恢复为新一版，用法页看使用统计。
- **模板变量与一键带入生成**：正文里的 `{{变量}}` 可声明标签 / 提示 / 选项；使用面板填值后实时预览最终文本，缺值点名并把焦点移过去；`generate_image` 接受 `prompt_id` + `values`，由服务端渲染（缺值 400），记录里的画幅与档案作默认、请求可覆盖；预览可「存为素材」，预览 / 采纳次数按版本记回提示词；素材库生成面板可「从提示词库选」，手写生成的预览可「存为提示词」。
- **AI 起草与打磨**（任务键 `prompt_compose` / `prompt_refine`）：一句话想法 → 候选提示词（缺省 3 条，可要 1–3），或对当前提示词列出改进点并给改写版。候选只是草稿：采纳进编辑器，点保存才入库；「换一批」与打磨不读 AI 缓存。
- **导入导出与起步模板**（视图头部与空态有入口；导入走两段确认，同名 id 可跳过或改名）：`GET /api/prompts/export` 与 `POST /api/action/prompt_import` 是同一种 JSON，任一项不合法整批拒且一条不写，id 撞名可跳过或改名；`POST /api/action/prompt_seed` 载入 6 条随包起步模板（占位内容、不含模型名），按 id 幂等。

### Changed
- `generate_image` 的模型改由媒体档案决定（入参 `profile`；档案不存在或未配置 → 400），素材库生成面板的模型芯片换成「媒体档案」下拉；`params` 收紧为白名单，只认 `negative_prompt`（≤ 2000 字符），其余键 400。
- 负向提示是否随请求发送由方言表决定（FLUX 系不支持，其余未核实按不发处理），记录里的负向文本照存；`GET /api/prompt` 附带 `negative_policy` 供界面说明。
- README 视图数对齐 13；ARCHITECTURE 增「提示词中心」一节；DATA_LAYOUT 补 `media_prompts.d/`。

### Fixed
- 确认框打开期间，⌘K（命令面板）、⌘1–7（视图切换）等全局快捷键仍然生效；且两个确认框叠放时，点一次「确认」会同时触发两个回调。现在确认框打开时全局快捷键一律失效（Esc 仍为取消），新确认到来时先把未决的那个按「取消」结算。
- 素材库生成面板的模型按钮此前实际无效（选了也会被档案里的模型覆盖），现改为「媒体档案」下拉。
- 人物卡的幂等去重把秒级时间戳也算进了「内容相同」的比较，同一张卡跨秒重复提交会被误报为「已存在且内容不同」；现在比较时忽略时间戳。

## [0.6.0] - 2026-11-26

三线扩展 + 双闭环打通 + 发布真跑通。自 0.5.5 起 9 个提交、全量测试 3,584 passed。

### Added
- **本地 TXT 书籍（B1）**：core/localbook 五模块（编码探测 UTF-8/GB18030/Big5、章节规则族+自定义 JSON 规则、目录规整、现读章节）+ 书架 CRUD/6 端点 + from-local-chapters 素材化（正文不复制，只读磁盘原文件）。
- **视觉编辑 2.0（B2）**：Element 层级扩展（z/opacity/locked/visible/blend）+ Background 五型（纯色/渐变/径向/纹样/图片）+ image_slot + 6 个新模板（共 11）+ 三栏编辑器（模板图层/画布/属性背景）+ 发布中心封面深链入口 + 文章搜索 datalist。
- **多媒体与视频发布（B3）**：本地视频登记（ffprobe 时长+ffmpeg 首帧、缺席如实置空）+/media/ 双域只读路由+编辑器插入媒体（图引用/:::video 块）+channels/douyin/xhs 视频物料包（video.mp4/poster/meta.json 含章节时间点/README）。
- **书籍搜索实时渐进重设计**：引擎 SSE /search/stream 逐批推送、并行/串行双模式（串行乱序+单源 6s 上限）、前端渐进渲染（源计数/逐源分组/停止）、详情懒加载（成败有话）、返回列表保持、网页阅读三步骤条。
- **素材查看器四型内容面**：text/crawled→Markdown 沙箱 iframe 渲染+原文切换、>3 万字大小门控+加载全部、localbook 现取全文、image 灯箱、video 内嵌播放。
- **跨源去重与分页**：按 (name,author) 归并且保留 variants 源清单、诚实计数（命中/去重/已显示）、显示更多分批、N 源变体换源阅读。
- **musespiral 手册**：7 篇设计/架构/特色/实现文档+13 张图+16 张截图，经 dir 源导入 Studio 素材库，可直接入池写作。

### Fixed
- **45004 发布阻断**：公众号 digest 上限 120B，中文 3B/字×54=162B 超限——UTF-8 安全字节截断（回退完整字符边界防乱码）；实测草稿创建成功（media_id 已返回）。
- **40164 IP 白名单**：PolessVPN TUN 全局劫持出口 IP 漂移——代码层绕行尝试（curl --interface 物理口），最终以关闭 VPN 直连解决（环境问题如实登记）。
- **手册入库三缺陷**：dir 源采集只存 local_path 不存正文（无法检索/AI 拿空）→ 落 payload.text；创作池只补拉 localbook 单源 → 泛化为所有启用 dir 源；搜索只看顶层 title → 兼容 origin.title。
- **渐进搜索四断点**：localbook 素材无 payload.text 致 AI 生成空/池不可见、素材池 score 截断、API 参数名 source_id/source 混用、launchd PATH 缺 homebrew 致 ffprobe 探测失效。
- **视觉编辑五缺陷**：发布中心零入口、导出产物路径不明、article-long 参数空（服务端取材+前端回填）、下拉无搜索、模板切换选中残留。
- **审查批回归三连**：detail 包形态误删、_IMMUTABLE_CACHE 常量丢失、Python heredoc \n 断链致整份 JS 语法错误——全部恢复并新增 node --check 语法门。
- **双闭环 F1 批**：导出默认 B 路（产物可寻）、章标题从正文剥离、媒体选择器显示标题、pack overwrite 参数、大文本门控边界。

### Changed
- 书籍搜索默认并行模式（32 线程/45s deadline 部分结果），串行观察模式供本地学习。
- 视觉导出默认后端 B 路（服务端产物落 .design/），A 路明确为浏览器下载语义。
- PyPI 0.5.5 → 0.6.0；生产 runtime 同步升级。

## [0.5.5] - 2026-11-25

前端全景审查（21 截图 × 代码核查对抗性审查）驱动三批打磨落地。

### Fixed
- **图标失控（P0）**：`mdpubIcon` 生成的 SVG 无 `width/height` 属性，部分渲染路径（源卡片/搜索结果组头）不在 CSS 约束选择器覆盖内 → 源卡片下半巨箭头、搜索结果 1153px 图标；生成端 TAG 加固定尺寸根治全站。
- **搜索失败渲染成「0 结果」（P0）**：源中枢统一搜索 job 失败（引擎超时）时被静默吞成「书籍里没找到」——用户无从分辨引擎故障与真无结果；补 `failed` 分支：错误卡（「引擎读取失败：<原因>，这不是没有找到」+ 重试按钮）+ 引擎行联动失败态 + 组头 ✕ 标记。
- **读取失败伪装空态（P0）**：11 处 `getJSON` 空 catch 把服务端故障显示成「还没有数据」（loadSources/loadStats/loadColls/…），用户把故障当配置问题排查；新增 `loadFailHTML` 公共失败卡（警示配色+重试）统一改造。
- **批量裁决两处回归**：`cmBlocksClick` 重构丢失 `var` 声明致 `sb is not defined`（块区点击全断、decide 请求不发）+ `data-cm-keepall` 属性孤立引号吞后续 HTML；13 e2e 全绿。

### Added
- **素材→创作直通**：素材行与详情抽屉加「加入创作」——有 composing 会话直接入池（单会话）或多会话选择弹层；无会话跳创作工坊并提示；补上素材库侧唯一的闭环断链。
- **FAIL 徽章直链**：发布中心文章卡 FAIL 徽章可点 → `#article?tab=checks`（修复路径直达，原默认进编辑 tab）。
- **草稿块批量裁决**：「全部保留（N）」按钮，逐块走单块 decide 接口带进度反馈。
- **搜索等待计时**：骨架屏「已等待 Ns」动态文案（长搜索不再无反馈静默等待）。

### Changed
- **浮层统一收口**：视图切换自动关闭命令面板/阅读面板/全局弹层（原 ⌘K 跨视图残留遮挡页面）。
- **空库首落地**：无 hash 首载且文章/素材双空 → 落地源中枢（流程起点）而非发布中心（流程终点）；空库显示「三步走：接源→攒素材→写成稿」主线横幅。
- **badge 口径说明**：侧边栏三徽标加 title（素材=未读/发布=待审/源=异常源数）。
- README 视图数对齐（12 视图）；设置页 AI 卡补 `ai config` CLI 指引。

## [0.5.4] - 2026-11-25

### Added
- **本地目录源（dir）采集落地**：注册本地文件夹 → 扫描 .md 文档 → 引用型素材（只记路径不复制正文，与知识库同族语义）；重扫幂等；`config.path` 注册必填。
- **源中枢重设计（源=流水线输入端）**：9 列技术表 → 源卡片（读什么→得什么/只在本机或会访问外网/素材·未读·上次正常）+ 流水线位置条（源中枢→素材库→创作工坊→发布中心）+ 「还能接什么」连接器目录；与「插件」页同一套输入/处理/输出词汇，新人可触类旁通。
- **添加源对话框**：选类型卡 → 填一件事 → 「测试连接」（登记前探测，`POST /api/sources/probe` 零落盘，失败是信息不是错误）→ 接上（源 id 自动生成，不再要求手填 kebab-case）。
- **统一搜索**：一个输入框三路——书籍（bookengine job）/ 素材（素材库）/ 网址（粘贴即网页阅读）；引擎缺席时书籍组降级说明，素材与网页不受影响。
- **阅读面板（独立 reader 视图）**：书籍详情（封面/作者/换源/目录）→ **点章先读后决定**（`GET /api/book/chapter` 零落盘代理，超长截断 200k）→ 选章入素材库（本章/最新 5 章/最新 10 章）；网页读完 → 存入素材库（确认闸）/ 存入待决区；字号·纸张/夜间·专注模式。

### Fixed
- **URL 导入书源后订阅管理为空**：从 URL 导入书源包（语义即「订阅一个书源包以便自动更新」）落库成功后自动登记订阅，消除「导入成功但订阅里什么都没有」的困惑；JSON 纯文本导入不登记。`import_apply` 响应新增 `subscribed` 字段。
- **底栏版本号硬编码漂移**：模板写死 `musespiral v0.5.2`，发版后不同步；改为构建期从 `__version__` 注入（`build_ui._inject_version`）。

### Changed
- 测试环境脆弱性修复：引擎契约测试改为打桩「不可达」，不再假设本机 8792 端口一定空闲（本机可跑真实 JVM 引擎时原测试会误红）。

## [0.5.3] - 2026-11-24

遗留问题 W16-W19 四工作流落地（体积口径/订阅前端/真引擎/DOM 测试层）。

### Added
- **订阅管理前端**（W17）：书籍视图订阅子态全 CRUD——列表（URL/间隔/静默/状态灯）+ 新增/更新 + 删除确认 + 单源/全部刷新，消费 5 个 booksource 端点。
- **Playwright 书源引擎**（W18）：`browserRule` 子对象（纯 CSS 选择器，不动 legado 键名）驱动本地 Chromium 抓取，四方法（搜索/详情/目录/正文）与 bookengine 同契约；引擎检测顺序 mock→JVM→Playwright→缺席，状态灯如实三态；`examples/booksources/` 三个示例源。
- **DOM Snapshot 测试层**（W19）：11 视图 + 书籍三子态真实浏览器断言（13 用例），首批退役 19 个字符串锚。

### Changed
- **体积口径双轨**（W16）：首屏 gzip ≤50KB / 单视图 gzip ≤15KB 成硬门；磁盘总量降为观测告警（原门量的是仓库体积非用户体验，web.dev 行业标准挂传输面）。
- bookengine 自检 `check_endpoints` 修正 `cli.book_toc`→`cli.toc`（原方法名笔误致自检异常）。

## [0.5.2] - 2026-11-23

发布前全功能实测批（46 CLI / 128 端点 / 12 插件 / 11 视图，真实浏览器 + 真实 API 全扫）。

### Fixed
- **素材库「沉浸」布局不展开**（实测 0/200 行）：`<details>` 的 `open` 被误写成多余 class 名
  （`class="mat-row open"`）而非 attribute，三种布局切换在视觉上全部失效。修为真 attribute。
- **书籍搜索此前是空壳**：灰灯与体验模式已就绪，但按 Enter 只弹「R4 批开放」提示不发请求。
  接上 `POST /api/book/search` → job 轮询 → 结果卡渲染 → 点结果进详情（12 章目录）。
- **bookengine 缺管理入口**：新增 `musespiral bookengine status|demo|check` 三命令 +
  三态灰灯（未建设/体验模式/可搜）+ 解释型引导卡 + 体验模式一键开 + FAQ 章节。
- **书源 URL 导入慢**：`preview`→`apply` 重复拉取 20MB（30.5s→13.0s，URL 原文一次性缓存）。
- **导入默认选中丢失**：分组代表取末条，末条是「已最新」时整组漏选（0→30 条）。
- **误导读时提示**：原文案「大包约 1-2s」实为 10-25s，致用户误判卡死关窗口；改真实计时器。

### Added
- `/api/healthz` 五键健康探针 · `musespiral doctor` 五项环境预检
- 文案一致性门（7 条机器门：CLI/状态词/插件计数/GIF/版本）
- `scripts/release.sh` 发版一条龙（清 pycache→文案门→构建→冒烟→隔离 venv twine→tag）
- `docs/DATA_LAYOUT.md` 数据面语义表（19 项家目录+6 类文章形态）
- CI 发版流水线（release.yml：tag→测试→构建→pycache 断言→gh release）

### Changed
- `agent_service` 1,046 行 → `services/agent/` 四簇包 + 20 行 facade（最大文件降至 422 行）
- CI 首次全绿（此前从未通过：uvx 未预装 / 裸 pytest 缺 sys.path / 依赖面缺 numpy 等 20 处环境耦合）

---

musespiral 全部期次变更记录。格式参照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，按期次组织（F 编号对应主设计文档 `docs/项目方案/musespiral-公众号图文自动化设计.md` §九~§十八）；日期为该期落地日期。

## [0.5.1] - 2026-11-23

> 运维发布改良 W1 波（正典=`docs/项目方案/musespiral-运维发布改良设计-2026-11-23.md` §二）的收口小版：健康/诊断面 + 运维建制 + CI 发版流水线，零行为变更（既有端点与契约锁全部原样）。收口时全量测试 **3231 passed / 1 skipped**（2026-11-23 实测，文案一致性门 7 条同绿）。

### Added

- **CI 发版流水线 `.github/workflows/release.yml`**（2026-11-23，W1-B3；tag `v*` push 触发：安装（与 ci.yml 同法 `pip -e .[test]`）→ 全量测试（同 ci.yml 命令）→ 构建前清 `__pycache__`（判例 J4 第一道）→ `python -m build` → **wheel pycache 断言**（`unzip -l | grep -c __pycache__` 必须为 0——0.5.0 缺陷 CI 化）→ `gh release create` 附 wheel+sdist（`permissions: contents:write` 最小授权）；**不上传 PyPI**——判例 J9（token 不进 CI secret），上传保持本地 `scripts/release.sh --upload`，两者分工以 workflow 头注释固化；独立 **zizmor job**（`--no-online-audits --persona auditor --min-severity high` 门：release.yml 有 High 即红；全目录扫描只记录——既有 ci.yml 的 2 High 留待既有 CI 改良批，不阻塞本线；actions 按 commit SHA 钉死）
- **`GET /api/healthz` 五键健康端点**（2026-11-23，W1-B1 as-built；设计原文「GET /api/health 五键」有事实性错误——九键面板 F20 已存在且前端 4 处消费，故实施裁决=新增 `/api/healthz` **轻面**：`{ok, version, uptime_s, jobs_pending, materials_total}` 恰五键机读（探针/`ctl.sh health` 专用，version 取安装态 `importlib.metadata`，未安装回退 `__version__`），刻意不入前端字面量集——旧九键 `/api/health` 一字不动，前端零字节；契约锁 GET +1，health 测试锁五键形状（J2：只断言 200 不算过）；全量 3231 绿（+11））
- **`musespiral doctor` 五项预检命令**（2026-11-23，W1-B1；credentials 凭证可读 / ai.json 配置形态与默认档案可达性（**不真实出网**——预检≠探活，探活是既有 `ai check` 的事，J9 边界）/ ffmpeg 在 PATH / kb_root.txt 指向存在目录 / 磁盘剩余水位；终端绿黄红三色表 + 退出码（全绿 0 / 有黄 1 / 有红 2）+ `--json` 供脚本消费；三路径测试：缺凭证→黄+exit1、全绿→exit0、ffmpeg 缺→黄不红；本地 `ctl.sh` 增 `doctor` 转发）
- **`deploy/log-rotate.sh`**（2026-11-23，W1-B2 as-built；设计原文 newsyslog 方案**证伪**——launchd 服务无 pidfile，重命名式轮转后进程继续写旧 inode；改 copytruncate 原地截断保 inode，`~/.musespiral/logs/studio.log` 2MB 真实文件链式轮转验证过）
- **`docs/DATA_LAYOUT.md` 数据面语义表**（2026-11-23，W1-B2；60 行覆盖 `~/.musespiral` 19 项家目录+6 类文章形态：哪个能删/缓存/存证/凭证，恢复路径）
- **备份自动化 launchd `com.wagic.musespiral-backup`**（2026-11-23，W1-B2；周日 06:30 跑 runtime `musespiral backup`，产物 tar.gz 落 `~/musespiral-backups/`，手跑 kickstart 验证产物 24.8MB 落位）

### Fixed

- **CLI 定位文案对齐流水线叙事**（0.5.0 PyPI 包 `--help` 首行残留「公众号发布工具」旧叙事——修复在 0.5.0 发布后入库，本版首次随包发布；同批立的文案一致性门 7 条（`tests/test_narrative_consistency.py`）作机器防线：CLI 定位/README 状态词↔classifier/README 插件计数/演示图绝对 URL/版本↔CHANGELOG 对齐）

## [0.5.0] - 2026-11-21

> 0.4.0（2026-11-13）之后的全部期次，按 Keep a Changelog 三类重组；日期为各批落地日。收口时全量测试 **2952 passed / 1 skipped**（2026-11-21 实测）。本版两大主线：**素材侧从零到全**（插件系统 9 内置插件——视频/音频/字幕/文档/本地媒体全进得来）与**独立开源**（许可证合规+改名 musespiral+AI 三态裁决）。

### Added

- **AI-3 重生成机制——AI 三件套（采纳/重生成/弃用）全就位**（2026-11-21，正典=《mdpub-AI产物裁决机制设计-2026-11-21》§2.3；素材域 `refine.regenerate(material_id, feedback=None)`——**复用不重造**：走既有 preview→adopt 链，版本链由 adopt 自动继承 REFINE-ITER 的 iteration 三元组，feedback 拼进 prompt 尾部、链上可直接 diff 新旧版；流水线域 `POST /api/pipelines/runs/<id>/regenerate {step, feedback?}`——**前序节点零重跑**（local-file/transcribe 产物确定），旧产物归档 `outputs.v{N}.json`、新产物 status 重置 draft、config/wiring 从 meta 重建；复核 6 条 medium 全部已修：①重生成丢 config/inputs（mode 参数回缺省）→ meta 落 config ②article-writer 重生成后 sink 永久陈旧 → 加回灌通道+`_REGEN_STEPS` 扩 ③md 归档指数化（3 次重生成产出 8 份同容副本）→ `_ARCHIVED_MD_RE` 排除 ④run 版本链只写不读 → 加读面 ⑤key-segment 重生成命中 AI 缓存变假重生成 → 重生成旁路缓存 ⑥iterations.js 用 `window.prompt` 违反红线+测试假门（`_all()` 不含懒加载产物）→ 自定义弹层+`_all()` 扩域到所有懒加载 assets；POST 契约 64→**72**；2919 passed / 1 skipped（+24））
- **AI-1 三态裁决——AI 产物默认是建议，用户决定是否采纳**（2026-11-21，正典同上；插件层默认 draft：key-segment ranges 每项 `status='draft'`、article-writer `article_status`，`config.auto_adopt` 默认 false（设 true 保留旧行为）；消费方 material-sink 上游 draft → 素材 `meta.ai_status='draft'`，triage.enabled 仍恒 false（preview 红线未动）；裁决端点 `POST /api/pipelines/runs/<id>/adopt|discard {step, indices?}`，非法参数 10 例全部 HTTP 400 可读中文 error 零 5xx；读面 `GET /api/pipelines/runs/<id>` 增 `ai_verdicts={node_id:{port:status}}` 通用映射（owner 裁决：加映射而非标量，一次解决人物卡/标签状态同类需求），老 run 无 status 时该键缺席前端不渲染；前端徽章 draft→琥珀「AI 建议」/adopted→无/discarded→灰，壳零增量（49,124B 原样），增量全在懒加载 plugin-run.js（+3,796B））
- **REFINE-ITER 素材打磨循环——版本链 + diff + 回退**（2026-11-21；迭代元信息 `META_ITERATION_KEYS=(iteration, iteration_root, iteration_of)`——不新增素材类型沿 sub_type 纪律；adopt 增 `as_iteration=True`（链根继承：源是 derived 且有 root 就继承，否则自己当根；iteration_of 指向前一版），False 保持旧行为、既有 test_refine_* 逐字节未动；`list_iterations` 同链根按 iteration 升序 + `diff_iterations` 复用 core/version/diff（不新写算法）；GET 契约 44→**46**；前端打磨历史 tab 拆独立产物 assets/iterations.js（5,544B 懒加载，壳增量 0）；体积锚三层级重构：一级硬门=首屏（抬总量前提 <70%）/二级=单产物上限/三级观测=总量（判增长率不判绝对值）——把「仓库体积运维指标」与「用户体验」分开，超锚的 5,368B 全在懒加载产物）
- **PL-9 local-scan 本地媒体搜索**（2026-11-20；roots 白名单+隐私目录硬排除（Library/Containers、Caches、Application Support、node_modules、.git——**绝对分量匹配**，root=~/Library 也无法绕过）+ 限额防卡死 + ffprobe 并发探测（≤4、单文件 3s）+ 结果按大小降序 + 符号链接不跟随 + 权限拒绝静默计数；真机测出并修两处真缺陷：①限额算错对象导致漏扫（原对每个 dirent 计数，repository/ 下数千无关文件几秒吃满 50000 配额 → count=0）→ 只算「目录+命中媒体文件」②MAX_ENTRIES 对巨型仓偏紧（40836 已近顶仍 truncated）→ 提到 200000 后 repository/ 全扫 count=29、truncated=false、150.3MB、6.8 秒；真机验证 depth=6 → 5 文件/36.2MB、depth=10 → 29 文件/150.3MB；2837 passed / 1 skipped（+19））
- **DOC-1 doc-extract 插件——补文档源最大空洞**（2026-11-20；此前素材上传仅 4 种图片、书籍仅 .txt，PDF/DOCX/EPUB 进不来——doc-extract 一插件四路提取器（pdf/docx/epub/text，PDF/DOCX/EPUB/Markdown/TXT 五格式）文档源首次可入；选型裁决（GitHub API 实测）：docling ★70,813 MIT 格式最全但依赖 2-3GB → 轻量组合 pdfplumber+python-docx+ebooklib ≈7MB 覆盖 90% 真实文档，扫描版 PDF 留 v2；**扫描版可读拒绝**——全文可提取字符/页均值 <50 判「疑似扫描版需 OCR」绝不静默返回空文；四路提取器全部可选依赖（缺则 MISSING_DEP 可读指引）；三格式真实验证：PDF bitcoin.pdf 179KB→9 页/21,235 字符、DOCX 381KB→6,362 字符、EPUB 44MB→154 章/2,012,013 字符；素材上传 accept 就地扩展、输出喂 refine_service 联通（2818 passed / 1 skipped，+24））
- **批2 小说前端 UI + 源级 AI 配置**（2026-11-20；N-1 小说模式前端——E-5 从半成品转完整：compose 右栏 `#cm-novel` 挂载点（壳仅 +26B），kind=novel 两折叠区（📖 前情提要 AI 刷新/编辑/保存+章节覆盖；👥 人物卡挂已有/新建五字段/摘卡），kind=article 时面板**销毁**（innerHTML 置空，零小说 DOM 残留），kind 切换 chips **常驻两种会话**；N-3 源级 AI 配置——registry 增 `AI_CONFIG_KEYS` 四键+clean_ai_config（读侧宽容）+validate_ai_config（写侧窄门），只作用于该源素材的 digest/synthesis/tag，compose generate 不受影响（复核实测：源级 prompt_override 进 refine 请求体、不进 compose 请求体）；复核 1 HIGH+1 MEDIUM 已修：HIGH 创作工坊跨会话裁决串台（cmWork 缓存键只含轮号不含 slug，切会话后「保留」落进**另一个会话**的 decisions.json → 增 slug 字段并校验）、MEDIUM 小说模式 UI 单向门不可达 → chips 常驻；2794 passed / 1 skipped）
- **subtitle 插件——字幕文件直出 segments，跳过 ASR**（2026-11-20；.srt/.vtt 同构 transcribe：输出 segments=[{start,end,text,avg_logprob,no_speech_prob}]，与 transcribe 是同一位置的**可互换生产者**（有字幕走 subtitle、没字幕走 transcribe），下游 key-segment/frame-grab/article-writer 零改动即可消费；解析人工校对字幕比跑 ASR 快约 100 倍且无同音字误识；质量信号语义：人工字幕写 avg_logprob=1.0/no_speech_prob=0.0——「ASR 层面天然满分」，下游低置信告警不误报；勘误注记（2026-11-23）：输出**恒含 `media_path` 键**（无媒体输入时值=None，下游 frame-grab 可读降级；有则透传供抽帧）——此行为 0.5.0 实含，非后续版本新增）
- **插件系统 PL-1~PL-6——契约/引擎/前端视图/首插件族/成稿素材库**（2026-11-20，设计正典=《mdpub-插件系统架构设计-2026-11-19.md》；PL-7 exec runtime / PL-8 插件市场为后续排期与远景，未随本版落地；内置插件集随本批+后续各插件批达 **9 个**）：
  - **PL-1 契约与加载器**：`core/plugins/types.py` 10 契约类型+`types_compatible`（ext/ 命名空间隔离）+ `core/plugins/manifest.py` pydantic 校验（六必需键+六可选键+权限表）+ `infra/plugins_loader.py` 目录扫描（单插件坏 manifest 隔离）+依赖探测 + `services/plugins_service.py` list/get/check（101 测试：契约 10×10 矩阵+坏 manifest 隔离+权限表对齐）。
  - **PL-2 执行引擎**：`core/plugins/context.py` PluginContext（log/progress/tmpdir/cancelled/artifacts_dir）+ `services/pipeline_service_plugins.py` Workspace（引用/值分流，INLINE_MAX_BYTES=1MiB）+ 四阶段执行（校验/执行/收集/清理）+ 失败即停保留 workspace 现场；job kind `plugin_pipeline`（KINDS 18→**19**）；独立复核抓 1 HIGH 已修——collect_output 大产物 read_bytes+write_bytes 整段进内存（GB 级产物成功态收集被全量加载，多产物叠加峰值=各文件之和），改 shutil.copyfile 流式复制（2631 passed / 1 skipped，+105）。
  - **PL-3 插件前端视图**：plugins/plugin-run 两视图（EXPECTED_VIEWS 9→**11**）——清单（kind 筛选）/详情（IO 表+manifest+权限+依赖全从 manifest 渲染）/新建（三步选择+契约校验阻止）/画布（节点链+实时日志+产物预览）；复核 3 条 high/medium 已修：后端路由全缺（四端点 404）→补齐（GET 42→**44** / POST 62→**64**）、前后端节点契约形状不一致（前端传完整 manifest、后端要 id 字符串，实测 UI 形状 100% 被拒）→修 pgBuildNodes 传 src.id、两套契约锁互相矛盾无对拍 →已对拍。
  - **PL-4+5 首插件族（视频→文字→切片→关键帧链路可跑）**：local-file（后缀白名单+ffprobe 时长探测）/ transcribe（faster-whisper 可选依赖缺则 MISSING_DEP 不崩，VAD 必开+防复读+**每段带 avg_logprob/no_speech_prob 质量信号**）/ key-segment（AI 双路径 chat_policed(task=plugin_key_segment)+规则降级+**时间戳吸附段落网格**）/ frame-grab（ffmpeg 抽帧+**窗口感知锚**）；TASKS 23→**24**（+plugin_key_segment）；独立复核 10 条 findings、4 条 medium 已修（时间戳不对齐→吸附、ts 落语音空洞→窗口感知、产物无回收→`musespiral plrun prune` LRU 保 5、编辑版跨节点串味→按上游节点读取）。
  - **PL-6 成稿与素材库（视频转文章飞轮闭合）**：article-writer（AI task=plugin_article_writer+降级双路径，**两路径都保留时间戳锚**，chronological/thematic 双组织模式）+ material-sink（preview 态落库+sub_type=video_article+provenance.chain）；TASKS 24→**25**（+plugin_article_writer）、META_SUB_TYPES (character)→(character, video_article)、PROVENANCE_OPS +plugin_pipeline、**MATERIAL_TYPES 保持 7 个不动**；E-4 segments 三端点接驳（segments 读写+按区间听原声）。
- **E-5 小说模式（前情提要 + 人物卡 + 冲突检测）**（2026-11-19，正典=《musespiral-专业创作者视角深度评审与改进-2026-11-18》§3.6「I3 小说上下文管理」；测试=`tests/test_compose_novel.py` 30 例；全量 **2544 绿+1 skip**）：
  - **前情提要（`novel_summary`）**：AI 摘要**前 N-1 章**（末章=当前正在写的一章，不进摘要——`core/composition/novel.prior_chapters_text` 按 `heading` 切章取用，L2 纯）→ <300 字硬上限（`NOVEL_SUMMARY_MAX`，剥围栏 + 字符截断兜底）→ 落 `session.json` `novel_summary` + `novel_summary_chapters`。**与 G-T4 滚动摘要并存且互不覆盖**（§3.6 两摘要各记各的：rolling=写到哪的近期脉络、novel=此前各章的情节账本），prompt 各占独立插槽。
  - **prompt 注入（本功能的关键）**：`compose_service.build_prompt` 插槽序扩为 `style → sources → novel → characters → rolling → draft → decisions`——两新槽**空则整节缺席**（不写空占位）、自定义 `compose.txt` 缺槽走缺槽回补、值内 `{{token}}` 单遍填充保持字面（沿用 G-T2×G-T4 修复批的 `_fill_slots` 纪律）；`compose/outline` 的 `expand` 分支（`OUTLINE_EXPAND_TEMPLATE`）同插槽同注入——**此前 expand 模板缺槽会让值被静默丢弃，本批实测抓到并补槽**。
  - **人物卡（`payload.meta.sub_type=character`）**：**不新增 `MATERIAL_TYPES` 取值**（正典给了 `sub_type=character` 与 `meta.character=true` 两条等价路，取前者）——人物卡是 `type=text` 载体 + `meta.sub_type=character`，五字段 `{name, role, appearance, speech_style, key_events}` 校验在 `core/composition/novel.validate_character`。建卡 `materials_service.add_character`（同名片同内容幂等 dedup、异内容拒绝——卡是快照不改写）；查/删复用既有 materials 面（`GET /api/materials?source=novel`、`POST /api/materials/delete`）。`model.validate_material` 增**豁免条三**：人物卡（sub_type=character）允许空血统（人工手写）与单条 generate 链（AI 起草后定稿）。
  - **会话挂卡与注入**：`session.json.characters`（素材 id 列表）+ `compose_service.add_character/remove_character`（挂卡幂等、摘卡不删素材、封版拒绝）；生成时按 `render_character` 渲染单行注入 `{{characters}}`（`- 林远（研究员）：外貌：…；说话风格：…；关键事件：…`，空字段整段缺席）。
  - **冲突检测（§3.6「AI 生成后自动检查」——提示不拦截）**：`services/novel_service`（规则表唯一持有者）+ `core/composition/novel.detect_conflicts`（L2 纯算法）。规则=`speech_contains` 触发词 × `line_pattern` 行正则 → `{block, line, character, rule, snippet, message}`；内置三规则（不用感叹号/无感叹号/短句），`~/.musespiral/novel_rules.json` 存在即**整体替换**（坏文件可读拒绝、生成路径降级零提示——**检测器配置失败绝不反噬已完成的生成**）。**生成文本零改写、块序列原样返回**（正典红线，误报可接受）；说话人归属=行内含卡上姓名（无法确证则不归属——误报成本高于漏报）。`generate` 与 `expand` 的响应/job result 新增 `conflicts` 键。
  - **端点 `POST /api/compose/novel-summary`（POST 61→62，契约 §3.18）**：**一个路由按 action 分流六形态**（同 outline/dual 的多形态纪律——任务书契约锁只 +1）——缺省/`refresh`=AI 刷新前情、`edit`（或直接给 `summary`）=手改、`kind`=会话种类切换（article↔novel）、`character_add`/`character_remove`=挂卡/摘卡、`character_create`=建卡（不依赖 slug，卡的家在素材库）。**GET 零新增**：kind/novel/characters/novel_summary 四项随既有 `GET /api/compose/session` 下发。`compose/new` 增 `kind?` 参数可直起小说会话。
  - **TASKS 22→23 键**：`novel_summary`（chat 键）——自动继承 routing / `prompts.d/novel_summary.txt` 覆盖级联 / `ai check` 逐任务探测 / F45 方言守门 / F79 per_task 预算。`PROMPT_SLOTS` 五槽 → **七槽**（`GET /api/settings` 的 `prompts.slots` 随之下发七项）。
  - **封版语义（与 rolling 的分野）**：novel 域全部写面在**已采纳会话上拒绝**——前情提要的唯一消费者是「下一章的生成」，封版后不再有生成；rolling 记的是「正稿已写多长」这一既成事实，故那里允许刷新（§3.13 判例）。
  - **前端：本批未落地（用户裁决）**——`assets/` 手写总量已达 367,766B、距 360KiB 触发线仅 874B，`test_m3_split_trigger_watermark` 的「触线即强制 M3 按视图拆分、不得再放宽锚值」条款要求先做拆分。**右栏「📖 前情提要」/「👤 人物卡」两折叠区排在 M3 之后第一批**；在此之前前端可用面=会话详情载荷 + CLI。零前端字节，assets 水位不受影响。
  - **契约文档**：新增 §3.18 节（六 action 载荷表/人物卡类型口径/校验面/封版语义/prompt 注入/冲突检测/前端延后说明）；§3.1 POST 计数 61→**62**、GET 计数 41→**42**（E-6 `article/diff` 亦在此轮补入目录——两批只更新了各自小节与 EXACT 锁、漏更本目录）；§2.6-1 slots 五槽→七槽；附录复核实测三处一致（GET 42 / POST 62）。
- **G-T5 TTS 朗读**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18》§六；来源=功能扩展探索 A3「正稿→音频，听稿校对/通勤灵感」；测试=`tests/test_tts.py` 28 例，**全部 mock `edge_tts.Communicate`、零外部网络**（另用非回环连接守卫插件实测 0 次外部连接尝试、40 次回环放行）；全量 2486 绿+1 skip）：
  - **依赖与出口性质**：新增 `edge-tts>=7.0`（pyproject 主 dependencies，收编设计 §6.2 的 `pip install edge-tts`）。**它是微软免费 TTS、零 API key，包内打 `speech.platform.bing.com` 一族——外部第三方服务而非 LLM**，因此**不经 `infra/ai/gateway.chat_policed`**（无 token、无缓存/预算/记账五段序）、**不进 `TASKS`/`routing`/`ai.json` 档案**（同 G1 media 域判例：非 chat 键混进白名单会被 `ai check` 用 chat 端点误探测）。服务层另留**调用期探测**（源码目录未装时给 `pip install edge-tts` 可读引导，不让整包 import 失败）。
  - **领域层 `core/tts/`（L2 纯）**：`voice.py`——声音白名单 7 种中文嗓音（`zh-CN-YunxiNeural` 缺省/男声自然、`YunjianNeural`、`YunyangNeural`、`XiaoxiaoNeural` 女声温柔、`XiaoyiNeural`、`zh-TW-HsiaoChenNeural`、`zh-HK-HiuMaanNeural`，单一事实源同时供 CLI `click.Choice` 与 Studio 校验）+ 语速串规整（`10%`/`+10%`→`+10%`，绝对值 ≤100%）；`script.py`——ParsedArticle → 朗读脚本（标题+段落/列表/引用进，**代码块/表格/图片/分隔线不进**；HTML 标签与实体剥到不动点——mistune `escape=True` 让 `<strong>` 与 `&amp;` 单轮各失败一次，实测抓到）。
  - **服务层 `services/tts_service.py`**：`synthesize(text, voice, rate, out_path=)` → `edge_tts.Communicate(text, voice, rate=…).save_sync()` → 临时文件 + `os.replace` **原子替换**（中断不留半截 MP3——半截文件会被 `<audio>` 播到末尾而不报错）；落盘前**魔数复核**（帧同步字/ID3，远端错误页拒收）；`synthesize_article()` = 解析→脚本→`<stem>.mp3` 落**文章同目录**（设计 §6.2 原文）。
  - **CLI `musespiral tts <article> [--voice] [--rate]`**：产物摘要一行（字数/字节/声音/语速），失败退 1；白名单外由 click 在参数层拒（exit 2，零合成）。同步执行（CLI 不经任务层，正典 §三-3）。
  - **`POST /api/action/tts_generate`（POST 59→60，契约 §3.16）**：`{article, voice?, rate?}` → job **`tts_generate`（KINDS 17→18）** → `result={output, path, voice, rate, bytes, chars}`。形状/白名单/语速非法一律 **400 且零 job**；远端失败落 `job.error`（脱敏可读）。**`GET /api/tts/file`（GET 33→34）**：MP3 字节流（三道门=路径边界/仅 `.mp3`/魔数复核；不打 immutable 缓存头——重朗读覆盖同名产物应听到新版）。
  - **Studio**：文章详情工具条「🔊 朗读」按钮（与「标记已审」同排）→ 提交 job → 轮询 → `#tts-bar` 展开原生 `<audio controls preload="none">`（零自研音频栈）+ 摘要行；切文章即收起旧音频。实现落独立产物 **`assets/tts.js`**（4.5KB 懒加载，同 quickstart/outline/rolling/dual 判例——core.js 只多一个装载字面量与任务面板 `JN` 一个键）。
  - **体积**：壳 44,590→45,004B（+414 朗读按钮与播放栏）；`assets/tts.js` 新增 4,555B；core.js 204,637→204,681B（+44）；core.css 62,970→63,367B（+397 `.tts-bar`）；手写 assets 总量 **359,377B——距 360KiB 触发线 368,640B 仅余 9,263B（水位告警重开）**，两锚据实重估壳→46,000B、assets→361,000B（下一批前端改动前必须先看 M3 按视图拆分）。
  - **契约文档**：§2.4 表 +2 行、新增 §3.16 节（出口性质/载荷表/朗读脚本口径/产物纪律/三条门/前端消费/测试面）；§3.1 GET 目录口径修正（原「33 条」实为 41——R0/R3 两批只更新小节与 EXACT 锁、漏更目录）+ POST 59→60；§1.4 `kind` 枚举 17→**18** 补 `tts_generate`（集成轮补齐——批内只更了 §3.16/§2.4，漏 §1.4 枚举清单；doc 词表与 store KINDS 程序化 set 相等验证）。
- **G-T6 静态站导出**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18》§七；来源=功能扩展探索「内容自主权——已发布正稿归档为零 JS 纯静态站」；测试=`tests/test_site.py` 11 例，全量 2486 绿+1 skip）：
  - **口径（只导已发布）**：publish_log `action=='publish'` 去重清单——draft（草稿）与 uploaded（仅交付回执）一律不导出；日志读序复用 `publish_log_service.merge_logs`（root 优先+home 补充+去重+demo 滤除，不另起口径）；解析失败/源缺失 skip 记入 `result.skipped` 不阻塞整站（其余文章照常导出）。
  - **纯渲染层 `core/site/exporter.py`（11,964B）**：三支纯函数 render_article_html / render_index / render_rss；正文复用发布链 `core.content.renderer.Renderer`（md→html 同一实现，静态站与正稿视觉一致）；纸墨 token `<style>` 内联（studio/ui.css :root 子集）；RSS 2.0 + `guid isPermaLink`（`--site-link` 给定时绝对 URL）+ RFC 822 pubDate。
  - **编排层 `services/site_service.py`（6,832B）**：`build()` 逐 HTML 跑 `external_resource_refs` 零外联断言 fail-closed（`<script>`/`<link>`/`@import`/`url(http`）。**边界判例（2026-11-19 复核）**：正文外链 `<img>`（Markdown 图片）属**内容面**照原样导出、探针不拦（实测 `https://cdn.example.com/pic.png` 探针返回空）——离线/防盗链环境会裂图，是否拉平为本地资源留产品裁决；「自包含」声称已收窄为「零外联 script/style」并注于 exporter 模块头/探针 docstring。
  - **CLI `musespiral site build --output <dir> [--root] [--title] [--site-link]`（`commands/site_cmds.py` 2,027B）**：CLI-only——**零 Studio 端点**（路由表 GET/POST 零新增）、**零 job kind**（KINDS 仍 18）；报告已发布 N 篇/写出 M 篇/跳过明细，失败可读退 1。`cli.py` 注册（`cli.add_command(site)`）。
  - **体积锚**：后端纯 Python 零前端字节（assets 水位不受影响）——exporter.py 11,964B + site_service.py 6,832B + site_cmds.py 2,027B + `core/site/__init__.py` 372B + test_site.py 10,469B。
  - **测试面**：11 例（三渲染函数形状/发布口径 draft 零泄漏/子目录 home_href 回根/fail-closed 注入即拦/CLI 入口与快照基线）；集成轮另跑真实子进程冒烟——index.html+feed.xml 结构、RSS 合法 XML+site_link 绝对链接、草稿零泄漏、产物 HTML 零外联独立复核，全绿。
- **G-T3 双模型对比出稿**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18》§四；来源=功能扩展探索 B5「同 prompt 双档案并行→对照选优，供应商可转换的终极验证形态」；测试=`tests/test_compose_dual.py` 13 例（含并发行为锚），全量 2445 绿+1 skip）：
  - **后端 `POST /api/compose/dual`（POST 58→59，契约 §3.15）**：三形态合一端点（同 outline 纪律，锁只增一条 POST）——`generate`=`{slug,profile_a,profile_b}` 读会话素材→同一 `build_messages` prompt 两档案**并行** chat(task=compose)（`ThreadPoolExecutor(2)`，耗时=max 非 sum）→两版原文+各自 usage；`pick`=`{slug,text,pick:a|b}` 选定版替换 session 末轮 blocks（复用 parse_ai_output+match_round，decisions 清空、rounds/N.md 同步）进正常三态裁决流；`keep`=两版各存 `draft_v_{a,b}.md` 独立草稿。generate **零落盘零 job**（对比是秒级探索非长任务）——「选优进正常流程」而非旁路。**两 profile 必须 ai.json 已配置**，不存在→400。不新增 TASKS（复用 compose 键，F79 usage 按 profile 分别记账）。
  - **前端**：创作工坊右栏 `details#cm-dual`「⚖️ 对比模式」折叠区（档案 select×2 从 GET /api/settings 读 + 并行生成 + 双栏结果含各自字符用量 + ⬅选 A/🔄保留双版/选 B➡）。实现落独立产物 **`assets/dual.js`**（5.3KB 懒加载；core.js 贴 M3 200KiB 拆分线，三个既有装载钩子合并为单循环避免触线，实测 core.js 204,637B 未触线）。node 行为断言抓到并修复 dSlug 未按视图过滤的真缺陷。
  - **体积**：壳 43,345→44,590B（+1,245 对比面板）；手写 assets 总量 354,325B——两锚据实重估壳→45,000B、assets→356,000B（仍远低于 360KiB 硬触发线）。
- **G-T4 滚动摘要（AI 记住写了什么，长文防前后矛盾）**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18.md》§五；来源=AI-reads-books「每 20 页滚动综合」的写作迁移；基线（G-T2 大纲 + 本批后端改动落地后、新测试未计入）**2344 绿+1 skip** → 本批后 **2370 绿+1 skip（+26：`tests/test_compose_rolling_summary.py` 17 例 + `tests/test_compose_rolling_ui.py` 9 例）+ e2e 27 绿）**：
  - **TASKS 20→21 键**：`rolling_summary`（chat 键，走 `chat(task="rolling_summary")`）——扩键自动继承 ai.json routing / `prompts.d/rolling_summary.txt` 覆盖级联 / `ai check` 逐任务探测 / F45 方言守门；计数锁 `tests/test_editor_ai.py::test_tasks_contains_five_editor_keys` 同步登记 21。
  - **触发（阈值 + 异步）**：正稿字数（去空白字符数，与编辑器 ed-chars 同口径）每跨 **1500 字档位**（`ROLLING_SUMMARY_STEP`）→ `POST /api/compose/adopt` 成功后由 `maybe_refresh_after_adopt` **起 daemon 后台线程**重算（未跨档零线程零 AI 调用；同会话锁串行防叠线程；摘要失败静默不反噬已完成的采纳）。档位记账 `session.json.rolling_summary_level` 单调推进——掉回低档再跨档会再次触发（删稿重写也刷新）。
  - **生成**：AI 输入=已写全文（真稿优先；会话内两次 generate 之间 draft 为空时取末轮块，见 `_working_blocks`），超 12,000 字取尾部并标注；输出剥 ``` 围栏 + **200 字硬截断兜底**（§五「<200 字」）；落 `session.json.rolling_summary`。
  - **prompt 注入（本功能的关键）**：`compose_service.build_prompt` 固定插槽序扩为 `style → sources → rolling → draft → decisions`；摘要非空即注入节「【到目前为止的文章脉络】（滚动摘要，供保持前后一致；与当前真稿冲突时以真稿为准）」，**空则整节缺席**（不写「无摘要」占位）；自定义 `prompts.d/compose.txt` 缺 `{{rolling}}` 槽走缺槽回补（同文本追加、不双标题）——`compose/generate` 的全部轮次（含 G-T2 大纲展开）自动携带，注入点唯一无第二条 prompt 组装路径。
  - **POST /api/compose/rolling-summary（POST 56→57）**：两形态载荷分流——`{slug}`=AI 刷新（`refreshed:true|false`、`chars`、`level`）；`{slug, summary}`=用户手改（不调 AI、**不推进档位**：这一档摘要已人工定稿，下次跨档才自动重算；清空串即后续 prompt 停注入）。同步瞬时零 job（同 refine preview/editor_ai 判例）；封版会话亦可刷新（触发点就在 adopt 之后）。
  - **前端**：创作工坊右栏 `details#cm-rolling`「📖 滚动摘要」折叠区（只读正文 + `🔄 刷新` + `✏️ 编辑` textarea + 「已写 N 字 · 距下次自动重算 M 字」进度提示）。实现落独立产物 **`assets/rolling.js`**（4,193B，ui.js 一行动态装载——core.js 距 200KiB M3 触发线仅余 39B，新功能一律独立产物，同 quickstart/outline 判例）；重载时机=hashchange + `#cm-rounds` childList 变化（renderCompose 每次重建它，adopt 后异步摘要落盘那次也自然跟上）。
  - **契约**：API 契约 §2.3 表 +10 行、新增 §3.13 节（数据面/两形态/自动触发/prompt 注入/错误面/前端消费）、§3.1 POST 计数 56→**57**；`tests/test_architecture.py` 的 `CONTRACT_POST_EXACT` 56→57 同批锁定。
  - **体积**：壳 42,804→43,345B（+541）；`assets/rolling.js` 新增 4,193B（浏览器实测抓到的编辑态恢复缺陷已修：`paint` 在 `#cm-rolling-text` 被 textarea 替换后重建只读骨架，回归锚 `test_rolling_paint_restores_view_after_edit_state`）；core.js +101B 装载钩子=204,761B（未触 M3 拆分线 204,800B，余 39B）；手写 assets 总量 341,182B → 锚 340,000→**342,000B**（仍远低于 360KiB 硬触发线 368,640B）。
  - **设置面同步**：`PROMPT_SLOTS` 四槽 → 五槽（增 `{{rolling}}`，`GET /api/settings` 的 `prompts.slots` 随之下发五项；契约 §2.6-1 已注记），与模板真实可用插槽一致。
- **R4 #books 书籍视图（详情态批）+ 集成接线轮（含复核修复）**（2026-11-18，正典=《musespiral-书籍视图前端设计-R4实施正典-2026-11-18.md》§二~§四 + 《musespiral-提炼管线前端设计-R3.5实施正典-2026-11-18.md》§二~§四 + API 契约 §3.10 五条；基线 2197 绿+1 skip（R3+R3.5 后端批）→ 前端批后 **2202 绿+1 skip（+5）** → 集成轮后 2208 绿 → **复核修复后 2217 绿+1 skip（+9：integration+1/book_fetch+5/jobs+2/studio_ui+1）**；ui.html 268,206B→**289,928B（净增 +21,722B——R4 正典 §六 自估 5-6KB 偏低 3 倍，估算偏低判例第三次）**，总门 272→**304KiB=311,296B 第十三次扩门**（主会话裁决：详情态全规格零砍，另为弹窗批 D1-D8 预留 ~24.9KB；任务书 4KB 线如实记 miss），防回涨锚 `AFTER_P1_BYTES` 重锚 289,928 → 修复轮真取消落地 +440B=**290,368B（第 3.5 次锚更新，304KiB 门内）**；构建双跑同 sha256 `062440ca…`）：
  - **前端批（R4 详情态+R3.5 四触点，按任务书特性全量落地）**：#books 三子态 hash 驱动（`#books` 默认搜索 / `?book=&source=` 详情 / `?tab=subs` 订阅）+ 导航八视图（供给组第三入口「书籍」+VIEWS/CRUMBS/GK `b` 键/⌘K 跳转同步）；详情态全规格=info/toc 引擎代理读面（absent→灰灯卡）+ 卷分组目录（500+ 章按需渲染：首卷内联、其余卷 `data-pending` 展开才渲染，toggle 捕获监听）+ 标题过滤（只视图不改勾选）+ 范围 chips（全部/最新 5/10/自定义起止，单选即批量设勾）+ 卷全选 + 换源清勾选重拉 + sticky 操作条（已选 N 章·合计约 X 字 + 分章/合并 radio（合并=后端批占位 disabled）+ AI 提炼 switch 默认开 localStorage `musespiral-book-digest` 记忆）；入库=POST /api/materials/from-chapters（confirm 闸端点承载）→job book_fetch→900ms 轮询（jobs `phase` 粗粒度 + `/api/agent/runs?id=` 步级双源——**第二源原恒 404，集成轮补缝见下**）+ 完成 toast 与深链 `#material?q=book:"<书名>"` + 取消=停跟踪任务后台继续；R3.5 四触点=T1 switch（关=「原始文本直入」提示）/T2 步级进度（`.syn-step` 三态+cache✓ 青黛徽）/T3 素材行《书名》第 N 章深链+「未提炼」琥珀徽（`distilled=false`）+ 抽屉来源行/T4 抽屉「原始章节」details 就地展开（>50k 两段折叠「展开全部」带 `full=1`）；搜索态=大搜索框（Enter 未接结果渲染→toast 引导，R4 批占位）+ 引擎灯（GET /api/booksource/engine 绿「可搜」/灰「未就绪」+absent 引导卡+搜索框 disabled）；订阅态=CLI 引导占位卡
  - **集成接线轮收口（2026-11-18，本条目）**：①**步级进度双源补缝**——后端提炼 plan 原只跑不存证、前端 agent runs 第二进度源恒 404（前端骨架降级兜底可用但步级明细永不出现）：`agent_service` 新增 `open_attached_run`/`finish_attached_run`（挂 `agent_runs/<job_id>/`，与 agent_run 读面**同形**：steps/<n>.json 正文+run.json 计数合并；`_interrupted_run_ids` 扩 book_fetch kind——孤儿恢复读侧标 interrupted）；`book_fetch_service` 提炼分支开/回填（**步 id=真实章节 index `digest_<index>`**——跨失败续跑 pass 不撞名，前端「第 N 章提炼」即真实章号；AI 全败 run 面如实 `failed`+error 而 job 按降级终态 done；**AI 未配置不建 run**——无假进度源 404 兜底；进度存证写失败不炸宿主 job——降级优先）；契约 §3.10-2 先行补「步级进度双源」段。②**mock↔灰灯对齐锁+五场景冒烟**：新增 `tests/test_book_integration.py`（终 7 用例）——mock 开=灯数据面 `status:ok,version:mock`+info/toc 12 章载入；mock 关=灯/详情/提交三面灰灯 200 语义；**全链冒烟**（mock 引擎供文+本地 OpenAI 兼容桩跑**真实 gateway plan**：job done 计数+agent runs 步级 digest_1..5+book_synthesis+`steps[0].out_text` 读面合并+素材行 meta.book 七键/license/ai_generated 徽面+原始章节按需加载与 mock 广告行清洗实证）；降级双锁（AI 未配置→全原文+无幽灵 run 404；interrupted 读侧单测）；**mock 分离源面守门**（`MUSESPIRAL_ENGINE_MOCK`/`mock_enabled` 全仓只许 `infra/bookengine.py`）。③**契约锁三处核对绿**：契约 §3.10 五条=路由表（routing GET 3+actions POST 2）=test_architecture `CONTRACT_GET_EXACT`(40)/`CONTRACT_POST_EXACT`(53)+域内第二道锁+前端 `CONTRACT_PATHS` 字面量五端点（engine/info/toc/original/from-chapters；`/api/book/search` 显式排除带理由注释）。④构建确定性：双跑 sha256 一致，289,928B=304KiB 门内=AFTER 锚同值
  - **复核修复轮（2026-11-18，两则 medium 缺陷全清）**：⑤**取消语义按正典落地（§2.2）**——原实现取消钮仅停前端轮询（「已停止跟踪——任务后台继续」）且全仓无 job cancel 端点：`jobs/runner` 新增**协作式取消**（`cancel(job_id)` 置检查点旗标+running 行 phase「取消中（于检查点生效）」/`is_cancelled` 检查点读/终态拒收 False/终态清理旗标）；`book_fetch_service.run_fetch` 贯通 `should_stop`——**取文逐章、提炼逐 pass 检查点**（pass 内不可中断：plan 是原子执行单元），取消=**已完成章（有提炼卡）保留入库、未完成章放弃不落原文**（放弃是用户显式决策≠AI 失败降级，两条路径分流——提炼循环在 pass 结果处理处即查旗标，取消章不进 degraded）；result 带 `cancelled:true`+note 明列「已入库 M 章，未完成 N 章已放弃」；新端点 `POST /api/jobs/cancel {confirm,job_id}`（`_ACTION_ROUTES` 53→54；契约 §1.4 取消条+§3.10-6 先行入档；终态 200 `{cancelled:false}` 幂等不误报/未知 404/缺参 400；KINDS 不变）；前端取消钮重写为真取消+终态 toast「已取消：已入库 M 章，N 章未完成」（正典红线 2 的 M/N 明列）+面板 amber 取消态标注，旧「停止跟踪」死文案与 `stopped` 态分支退役；测试四层=runner 旗标生命周期 2 用例（test_jobs.py）/服务层取消三场景（首章前/取文章界/提炼 pass 界——放弃章不降级不落库、缓存照写内容不丢）/端点形状 1 用例（test_book_fetch.py）/端到端中飞取消冒烟 1 用例（延迟桩+失败章编排，test_book_integration.py）/前端字面量锁 1 用例（test_studio_ui.py；CONTRACT_PATHS +`/api/jobs/cancel`）。⑥**可核验性断言补齐（§六验收 1）**——原两处夹具引用段（「> 原句 N」）不在章节原文中、无任何断言：提炼桩/夹具改为**从 prompt 清洗正文原句逐字摘取引用段**，断言两级落套——服务级正控（`test_quote_verifiability_card_quote_findable_in_cache`：run_fetch 落库后引用段在 `resolve_original_ref` 缓存原文中逐字命中）+端到端（集成冒烟经真实 gateway 全链后引用段在 `/api/book/original` 返回原文中命中）；机制面（管线支持核验）此前已由复核正控实证，本轮补的是设计要求的**自动断言验收物**；运行时不做引用审查（正典未规定未核验引用的处置——不虚构策略，留待后续批次裁决）。⑦契约 §3.1 POST 目录勘正：「46 条」系 R0/R3 批漏更本目录的陈旧计数——补齐 §3.9 五条+§3.10 两条+cancel 一条=**54 条**（枚举清单/EXACT 锁/路由表三处一致），本批 +1 同步在档。
- **R3 书源接驳 + R3.5 提炼管线（后端全链，零前端字节）**（2026-11-18，正典=《musespiral-书籍内容提炼管线设计-2026-11-18.md》+ 架构分期 §四 R3 行 + 《musespiral-提炼管线前端设计-R3.5实施正典-2026-11-18.md》+ API 契约 §3.10 五条；基线 2157 收集 → 2198（+41=test_book_fetch.py 单文件 40 用例 + 既有文件 1 处新增锚），全量 **2197 绿 + 1 既有 skip**；**ui.html 三源零改动**——本批只做数据面与端点，前端四触点（#books 详情态/switch/步级进度/未提炼徽）归后续前端批）：
  - **引擎客户端实调（G1）**：`infra/bookengine` 从抽象转实调——`/search`（POST 聚合）/`/book/info`/`/book/toc`/`/book/content` 四方法按前置分析 §6.1-6.4 响应形状校验（`_require_shape`，形状不符=集成故障→降级异常，不静默）；`available()` 3s 探活、`health()` 缺席返回 `{absent:true}`；**回环钉死**常量 `BASE_URL` 不可配置（无构造参数/不读 base env）；**`MUSESPIRAL_ENGINE_MOCK=1` 全链 mock 开关**——四方法返回确定性假件（health `version="mock"`，正文内含广告行/乱码行作清洗链夹具），供引擎 R1-R2 未就绪期测试与前端联调分离
  - **TASKS 13→15 键**：`chapter_digest`（逐章提炼卡，cache=true）/`book_digest`（全书综述，生成类恒不缓存）——扩键自动继承全套任务面（ai.json routing / `prompts.d/<task>.txt` 覆盖级联 / ai check 探测 / F45 方言守门 `core/agent` 扫描域 / `per_task.chapter_digest.daily_calls` 限额）
  - **`plans_builtin.build_book_digest(chapters)`**：N 个 digest 步（`chapter_digest` cache=true max_out=2000 budget_in=8200）+ ≥5 章追加 1 个 `book_digest` 综述步（`carry={digest_i: tail:2000}` 整卡尾携、`synthesis` 槽、max_out=3000，另给 `synthesis=` 显式覆盖供服务层补综述）；**`budgets.RUN_STEPS` 8→16**（9 章书=10 步、R4 前端「最新 10 章」=11 步，8 步上限会让主场景不可跑；in/out 字符上限不变且构造器仍按 Σ步上界自报 run 预算）；**零新编排代码**——步级进度/预算对账/缓存/失败存证全由 Phase D interp 免费提供
  - **清洗函数**：`core/booksource/clean`（L2 纯）——`extra_rules`（源级 replaceRegex 简化：编译后 `re.sub` 对，非法正则可读拒）+ 内置广告行正则表 + 乱码行判定（U+FFFD/C0/C1 占比阈值，短行放宽）+ 空白归一（行内去空/连续空行压缩/整体修剪）
  - **`services/book_fetch_service`**：选章 → 逐章引擎取文+清洗+**章节缓存**（`~/.musespiral/book_cache/<bookHash>/<idx>-<title>.txt`）→ `build_book_digest` plan 执行（**失败续跑循环**：首个失败章降级→剩余章重跑，预算触顶/连续 3 章失败→剩余全降级）→ ≥5 卡补跑综述（digest 步 cache✓ 全命中，仅综述新出账）→ 素材落库。**降级优先**（设计 §2.4）：AI 失败/AI 未配置/预算触顶/提炼开关关——四路都落「原始清洗文本 + `meta.book.distilled=false`」，**无 AI 环境金路径不断**；**部分成功是合法终态**（result 明列 `fetch_failed` M 完成/N 失败，仅一章未取到才 failed）；素材形态=一章一条 `type=text`（`origin.uri=book://<hash>/<idx>` 幂等锚、`license` 提炼卡 AI-GENERATED+`meta.ai_generated` / 降级 UNKNOWN、`meta.book` 七键含 `original_chars`/`distilled` + `meta.original_ref`、`chain=[{from_id:sourceUrl, op:"book_fetch"}]`、`triage.enabled=false` 初始）+ 综述一条（`uri=…/synthesis`）
  - **Studio 五端点（GET +3 / POST +2，契约 §3.10）**：`POST /api/book/search`（job **book_search**，提交前探活缺席→200 `{ok:false}` 灰灯）/ `POST /api/materials/from-chapters`（confirm 闸 + **提交期零落盘**——materials/book_cache 全由 job 写，形状校验与探活都在 submit 前 → 失败零 job）/ `GET /api/book/info` `/api/book/toc`（同步引擎代理，缺席 `status:"absent"`）/ `GET /api/book/original`（**三道门**：book_cache 边界（`resolve_original_ref` 同款 `_resolve_inside` 纪律）+ `.txt` 白名单 + 50k 折叠「前 20k + `full=1` 展开」）；jobs **KINDS 15→17**（+book_search/+book_fetch）；契约锁 GET 37→40 / POST 51→53 与路由表三处对拍绿 + 域内第二道锁
  - **素材模型扩位**：`META_BOOK_KEYS` 五键→七键（+`original_chars`/`distilled`）；`validate_material` **豁免条二**——原始 text 素材允许**单条 `book_fetch` 链**（from_id=bookSourceUrl 虚拟标记，与 G1 generate 豁免同构；其余 chain 组合照旧拒）
  - **既有锚点重锚（RUN_STEPS 上调的连带）**：`agent_service.build_run` 8 篇综合（9 步）现可执行（原「执行期被步数上限拒」的张力消解）、`tags batch` 分批大小 `_BATCH_CHUNK=8`→`budgets.RUN_STEPS`（16）、plan/budgets/D4 三处锚定测试同步改为 16
- **R0 书源域全链落地（纯 Python，引擎缺席全功能可用）**（2026-11-18，正典=《musespiral-书源功能架构设计与分期规划-2026-11-18.md》+《musespiral-书源功能前置分析-legado-2026-11-18.md》+ API 契约 §3.9 九条；HEAD 基线 2051 收集→2157（+106=书源域六测试文件 102+CLI 快照 booksource 组 1+复核轮回归 3），全量 2156 绿+1 既有 skip；**本批零前端——ui.html 逐字节零变化（268,206B，272KiB 门内，双跑构建同 sha256）**）：
  - **模型与导入（L2 纯，键名不可变生态铁律）**：`core/booksource/model`——BookSource 33 键全表照 `BookSource.kt` 实读+规则组五对象字段表（ruleSearch/ruleExplore/ruleBookInfo/ruleToc/ruleContent 逐键照 `rule/*.kt`）+归一（缺键补 Kotlin 声明缺省、类型宽容、**未知键原样保留**；规则组只解包不补键保 round-trip）+旧格式兼容一层解包（`unwrap_rule_group` 同构 legado INITIAL_GSON jsonDeserializer，不递归）；`importer` 四分支识别（① JSON 数组/单对象→`sourceUrls` URL 数组递归拉取**仅顶层**②绝对 URL→fetcher 注入拉取③拉回内容不再递归④纯 JS 单文件源可读错误「R1 建设中」不给误导性格式错误）；`merge` 三态判定（isNew/isUpdate/latest 按 lastUpdateTime 宽容取整）+importKeep 三开关（keep_name/keep_group/keep_enable；**customOrder 恒保留本地**——legado 原语义无开关）
  - **存储三件套（L1）+单一持有者（L3）**：`~/.musespiral/booksource_subs.json` 订阅表 / `booksources/index.json` 轻量投影（列表页不载规则大字段）/ `booksources/<sha1前16>.json` 规范 JSON **原样**——`services/booksource_service` 唯一编排落点：**导入预览零落库**（字节断言锚 test_import_preview_writes_zero_bytes）/ `import_apply` 唯一写面（selections 显式选择覆盖默认三态，未知 url 忽略）/ 订阅刷新状态机（间隔闸门→**先落 last_fetch 乐观戳（失败不回滚，legado cacheSource 同语义）**→锁外拉取→silent_update 直接落库**继承本地分组**/非静默进待确认缓存 `_PENDING` 取走即清）；`infra/booksource_fetch` 第四条出口线最简门（**https 强制**注册期执法+30s 超时+2MB 读满即停截断拒收+`#requestWithoutUA` 后缀去 UA 逐字同构+utf-8/gb18030 双解码；robots 不适用——订阅 URL 是用户显式提供的规则包地址）；`infra/bookengine` 抽象客户端——**回环钉死** `http://127.0.0.1:8792` 常量不可配置（不读 env/无构造参数），search/book_info/toc/content 四方法 R0 只立签名恒抛 BookEngineUnavailable（实调归 R3），`engine_status` 捕获缺席返回 `absent` 是返回值不是异常（前端灰灯数据源）
  - **Studio 9 端点（4 GET+5 POST）+CLI 面**：契约 §3.9 同批入锁——`CONTRACT_GET_EXACT` 33→37 / `CONTRACT_POST_EXACT` 46→51 与路由表三处对拍绿，域内第二道锁 test_route_surface_locked_to_contract；五 POST 全走 confirm 全局闸门；`musespiral booksource import <text_or_url> [--apply] / list / refresh [url] / subs add|del|list`——import 缺省=三态预览零落盘、`--apply` 落库，refresh 手动刷新旁路间隔闸门（force 缺省 true 显式语义）；素材 `META_BOOK_KEYS`（name/author/source_name/chapter_index/chapter_title）+`book_fetch` 血统动作常量扩位（R0 只定 schema 不写入，取文闭环归 R3）
  - **集成轮收口（2026-11-18，本条目）**：①端点族集成冒烟新增——make_server 夹具 9 端点全 200 + **URL 导入经假订阅文本**（fetcher 注入 monkeypatch `booksource_fetch.fetch`，②→③ 分支全链零真实网络）；②契约锁三处实数核对绿（文档 33→37/46→51 = EXACT 集合 = 路由表 37/51）；③设计正典 §六「族 7 端点」勘正为 9（§四表 7 行实含 9 端点按行数误计，代码 docstring 同步）；④构建确定性双跑同 sha256 + ui.html 与 HEAD 逐字节相等（零前端批断言）；⑤复核轮修复（八项复核记录两项可操作）——**零落库门补强**：既有零写门在空 home 取证（before={} 平凡成立）→ 新增 `test_import_preview_zero_write_on_populated_home`（先 add_sub+apply 落三件套，再对同 URL 旧版/新版各预览一次，全 home 字节不变）；**脏索引降级收口**：`_local_projection` 的索引回退行缺 bookSourceGroup/customOrder/enabledExplore 规范键，被 importKeep/静默刷新分组继承拿去合并会把导入值洗成 None/0/True（源文件被手工删而索引残留时触发）→ 新增 `_local_full`（合并偏好唯一取数面，只认规范 JSON 全字段源；三态判定仍走投影防 isNew 误判），import_preview/refresh 静默路径两调用点切换，双路径回归测试红绿对拍锚定（修复前 2 failed 实证）
- **G1 组合批：文生图 + F1 AI 治理读面 + E1 一键金路径**（2026-11-17~18，正典=`docs/项目方案/musespiral-文生视频文生图调研-2026-11-17.md` §四/§五裁决/§七 A-1~A-5 + 《musespiral-组合批设计评审记录-2026-11-17.md》四修正 + API 契约 §3.7 七条端点；1894→2040 测试绿（+146，含集成轮三条 make_server 冒烟 + 一条 adapt LLM 依赖勘正锚）；构建产物 265,901B 距 260KiB 门余 339B、`AFTER_P1_BYTES` 重锚同值）：
  - **G1 文生图（生成/采纳/连接验证三 POST + 预览字节流 GET）**：`infra/media_gen` 唯一出网出口——host 白名单 https 双上游（PROVIDERS 预设派生单一事实源）、请求恒显式 `response_format=b64_json` + URL-only 模型下载兜底（fetcher SSRF 门 + 8MiB 字节门 + 魔数复核）、seed 可选 + params 透传（model/prompt/response_format 三安全键不覆盖）、api_key 只进 Authorization 头、超时 120s；`services/media_gen_service` preview（**同步预览零落 materials**——A-2 服务端临时文件 `~/.musespiral/media_preview/<id>.<ext>` + sidecar，内存不撑爆；>24h 陈旧预览顺带 GC；「拒绝即消失不留痕」不建 job）/adopt（人工采纳**唯一写面**：临时文件搬正 + 统一转 PNG + tEXt 四键 prompt/provider/model/generated_at（GB 45438-2025 隐式标识合规）+ 缩略图 + 落库）/verify（`{base}/models` 探活三态 ok/down/**unconfigured** 回写 `media_health.json`，down 是返回值永不 4xx/5xx）；落库形状（裁决 1/4）：`type=image`、`license=AI-GENERATED`（第四枚举）、`payload.meta.ai_generated=true`、`origin.source_id=ai_gen`、`provenance.chain=[{from_id:"ai",op:"generate"}]`、`triage.enabled=false`（默认不进发现页推荐）、幂等锚 `generate://sha256:<指纹>` 同图重复采纳 dedup=true 零追加；`GET /api/media/preview` 前端 `<img>` 直指（形状 400/不存在 404/魔数不符 400，Content-Type 按魔数，预览临时态不发 immutable）
  - **评审四修正落位**：①media 档案**独立命名空间**——ai.json 同文件 `media_profiles`+`media_default`，不进 chat TASKS/routing（media 走 /images/generations 不经 chat()，进 TASKS 会被 ai check 用 chat 端点误探测）；chat/media 双命名空间互不擦写；`musespiral media config/list/verify` CLI 面，key 掩码零回显（canary 全链终检：错误文本/CLI 输出/落库行/预览 sidecar/健康快照全零命中）②同步不建 job（图像秒级~十秒级，job result 持久化=预览留痕违规）③E1 触发端点与 steps 执行体/CLI 分离补位 ④采纳统一转 PNG（tEXt 是 PNG 专属）
  - **F1 AI 治理两读面**：`GET /api/ai/usage?days=7`（`infra/ai/usage.summarize` 单一权威——与 CLI `musespiral ai usage` **同数同口径**；任务×档案聚合、命中不出账、days∈[1,90] 越界 400）+ `GET /api/ai/budget`（`infra/ai/budget.load` 三层预算读，缺省兜底零配置可用，零 secret）；设置面「近 7 日用量」pbar 条（对齐仪表盘 viz）+ 日预算行 + 文生图健康灯三态
  - **E1 一键金路径**：`services/pipeline_service`（check→title→cover→adapt→pack **混合管线**——**LLM 步=title+adapt**（2026-11-18 集成轮勘正「其余四步确定性」失实）：title 未配置走启发式 H1 照常写回；adapt 配置态四平台各一次 chat(task=adapt) 进 F79 预算、未配置 xhs/zhihu 启发式降级而 channels/douyin 抛 AdaptNeedsAI 可读引导——**无 AI 环境管线必停于 adapt**；check/cover/pack 确定性；串行调既有 service 非子进程；每步 `{step,status,detail,artifacts}`、**失败即停**保留部分产物、`--skip` 跳步、cover 1+变体 4+物料包 4=9 件产物）+ `POST /api/action/pipeline`（kind=`pipeline`，jobs KINDS 14→15；构造期校验在 `submit_to_runner` 内 `runner.submit` 之前完成——校验不通过零 job）+ `musespiral pipeline run` CLI；前端操作 Tab「一键到物料」btn-primary → job → 步级行（stepRows 任务面板与操作 Tab 同源同形）
  - **集成轮收口（2026-11-18）**：契约锁三处对拍绿——API 契约 §3.7 七条与 `CONTRACT_GET_EXACT`（30→33）/`CONTRACT_POST_EXACT`（41→45）/路由表实测相等；前端三面接线（G1 生成面板 idle→生成中→预览|失败状态机、F1 用量条/健康灯、E1 金路径按钮）；三条 make_server 冒烟——生成 preview→adopt **落库形状全对**（materials.jsonl 行同形 + tEXt 四键 + 读面可见）/pipeline 夹具文章**全链跑通**（POST→后台 job→HTTP 轮询 done 五步九产物）/用量条真浏览器渲染（mock 两读面→pbar 两行 + 条宽按峰值 + 日预算行）；**契约勘正（评审修复）**——「其余四步确定性」五处表述失实（adapt 实为 LLM 依赖步：配置态四平台各一次 chat，未配置 channels/douyin 抛 AdaptNeedsAI），契约 §1.4/§3.7、jobs KINDS 注释、pipeline_service docstring、本条目同步改为「LLM 步=title+adapt」并加回归锚 test_adapt_step_llm_dependency_unconfigured_fails_readable（无 AI → steps_done=3 停于 adapt、可读引导、pack 不执行）
- **Phase D F75-F79 AI 智能体层**（2026-11-17，M0-M4 五里程碑收官，正典=`docs/项目方案/musespiral-D智能体设计-2026-11-16.md`；1646→1894 测试绿（+248）；`infra/ai/client.py` 零改动、Studio 前端字节零增量；CLI 快照只增不删）：
  - **M0+M1 引擎与治理底盘**：`core/agent` 四纯函数模块（plan schema 校验/interp 顺序折叠/budgets 字符口径/plans_builtin 内置计划——零 I/O 零时钟零全局态，chat_fn 依赖注入）+ `infra/ai` 治理四件（cache 五元组 key 200 条 LRU/usage 只记计量不记内容红线/budget 全局+per_task 双层日预算/gateway `chat_policed` 五段序 ①查缓存→②预算→③chat()→④记账→⑤写缓存，命中免计费、BudgetExceeded 可读引导非崩溃）；TASKS 9→12 键（agent_extract/agent_synthesize/tag_suggest，自动继承路由/prompts.d 覆盖/方言守门）、jobs KINDS 12→14（agent_run/topic_radar，result 只放计数无正文）；架构门扩 D1-D4 四条（core/agent 纯度、gateway 只 import 同层、agent+gateway 域无 urllib 旁路、新模板方言守门——守门自身相对导入解析缺陷被抓出并修复，红绿对拍锚定）
  - **F75/F76 多步编排与双采纳（乙组）**：`services/agent_service` + `musespiral agent`（plans/run/runs/adopt）——synthesis_v1 三步（逐素材 extract→synthesize）走 job kind=agent_run、run 目录 `~/.musespiral/agent_runs/<run_id>/` 全程存证；CLI 进程内一次性 runner 轮询打印步级进度；构造期校验失败零 job 零 run 目录；run 级三级预算触顶→budget_stopped 保留已完成步；adopt 双目标（material=derived 素材 provenance.chain 全集+license 最严者胜+synthesis:// uri 幂等；compose=种稿 draft.md 会话，镜像 compose/new 形态）；`agent runs --prune` LRU 清理（keep 50，按 finished 新在前）；契约先行：API 契约 §1.4 kind 14 种+run→job 终态映射表、§3.6 五条端点全量落档
  - **F77 素材标签建议（甲组）**：`services/tag_service` + `musespiral tags suggest|batch` + `POST /api/action/tags_suggest`（同步 preview 不建 job，preview 即焚判例同 refine）；AI 经 gateway `chat_policed(task="tag_suggest", cache=true)`——同素材重看建议零网络零出账；采纳=并集超 12 保序截断→复用既有 `/api/materials/triage` 窄门（不另立写端点），materials.jsonl 采纳前字节不变
  - **F78 选题雷达（M3）**：`core/discovery/topic_radar`（L2 纯，三源聚合 radar/KB/星标、已写过 difflib ≥0.6 排除、kind/title 字典序并列确定性）+ `services/topic_radar_service`（快照史 ≤20 份 LRU+latest.json）+ `GET /api/topic_radar`（只读空态 snapshot:null）+ `musespiral topic-radar`（--refresh/--no-ai，hub down=down_sources 注记不阻塞 KB/星标腿）
  - **M4 运维命令收官**：`musespiral ai cache [--stats|--clear]`（条目概览/按 task 分布/全清零副作用）+ `musespiral ai usage --days N`（任务×档案 调用/命中/命中率/字符日汇总，读侧现算不回写）+ `musespiral ai budget [--set 点路径]`（daily_calls/daily_out_chars/per_task.<task>.<key>，tmp+replace 原子写，与 ai.json 分离）——CLI 快照 ai 组 +3 行只增；**契约锁三处对拍修正两笔**：§3.1 POST 标题 42→41（算术笔误，枚举/CONTRACT_POST_EXACT/路由表三处均 41）与 §1.4 kind 清单补列 `status`（14 词与 KINDS 逐词相等，首版起漏列），附录补 2026-11-17 M4 复核块
  - **复核修复批（2026-11-17，七项全清）**：①**run_id 路径穿越收口（high）**——`run_dir` 咽喉层白名单 `[A-Za-z0-9][A-Za-z0-9._-]`（compose _SLUG_RE 同款）+ `read_run` 穿越形态 None 兜底 + `GET /api/agent/runs?id=` 显式 400（契约 §3.6-4/§五 400 表增补；复现实测 `?id=../sneak` 曾可读出 home 下任意 JSON 含 api_key 明文、`adopt('../../x')` 曾可把 home 外伪 run 落库，修复后攻击重放全阻断）；②**license 据 run 存证（high）**——`run.json inputs.licenses` 构造期快照落盘，采纳按快照取最严（删 ALL-RIGHTS 源不再让综合稿许可变宽松；legacy run 无快照按 id 全集重建、缺失源记 UNKNOWN 参与最严）；③agent 步模板接通 F47 覆盖级联——`apply_prompt_overrides` 在服务层组装期应用（interp L2 纯函数不 import infra），`prompts.d/agent_extract.txt` 等对 agent/tag_batch 步真实生效；④gateway `chat_policed` 增 `template` 参（生效模板文本，F79.1 口径修正）——agent 步/`step_templates(plan)`、tag preview/`load_override or DEFAULT_PROMPT`、雷达增强/`AI_ENHANCE_TEMPLATE` 常量三路透传，内置模板变更也使缓存 key 变（此前仅哈希覆盖文件，tag_suggest 无覆盖时恒 sha1('')）；⑤`topic_radar_service` 补登 F45 方言守门扫描表（红绿对拍：注入 qwen 字样 2 门红、还原绿）；⑥架构门新增 D5「agent_service 写面仅 adopt_*」（add_material/new_session/DRAFT_FILE 只许出现在采纳函数体，违规样本自证）；⑦采纳前零写测试补齐 §七三处字节级（materials/正稿 *.md/既有 compose draft.md）
  - **红线断言**：client.py `git diff` 零改动；ui 前端源（ui.tmpl.html/ui.css/ui.js/ui.views 六视图/构建产物 ui.html）`git diff` 零改动；缓存/台账文件无 prompt 正文/无 api_key（结构 schema+canary grep 零命中）；jobs result 无正文；缓存命中不消耗预算（cache 在 budget 之前）
- **第二十期 F53-F58 素材库与信息源**（2026-11-16，M1-M4 四里程碑收官，1234 测试绿含 e2e）：
  - **数据面三持有者**：`~/.musespiral/sources.json` 信息源注册表（infra/sources/registry 单一落盘面，kebab id/type 枚举 radar_hub|kb|dir/rss 预留拒收/radar_hub base 回环钉死 127.0.0.1——SSRF 纪律延伸）+ `~/.musespiral/materials/materials.jsonl` 追加式素材索引（同 id 末次胜出读序合并；immutable 原始——payload 落库不改写，人工只动 triage 三键；删除=墓碑行+连坐清单+「素材已删」徽章非静默）+ jobs 增 `ingest` kind；core/materials L2 纯函数（模型校验/合并读序/连坐解析/分诊谓词，零 I/O 过架构门）
  - **F54-F55 采集与接驳**：ingest_service 双源刷新（kb 扫描→text 素材引用不复制；radar_hub 订阅表达式求值→radar_signal 素材 meta 四键 line/grade/score/url）；radarhub 只读客户端四端点钉死（/api/overview /api/radars /api/radars/<id>/outputs /api/health，宕机=down 状态不抛、灰灯不阻塞），不接 run/stop；「刷新全部」=串行单步循环（本地单人无调度器）；**重采幂等修正（2026-11-16 门红复测抓出）**：内容指纹剔除 fetched_at/triage——跨时重采等值跳过不改写（旧实现全行比较，重采 fetched_at 必前进→稳定撞 immutable ValueError，同秒背靠背测试走运相等掩盖缺陷；真 hub +37min 复测实证），真内容漂移仍 immutable 零写入 fail-fast，用户分诊态不被重采冲掉
  - **F56 发现页收编**：导航「发现」→「素材」Tab（view-discover 退役）；/api/materials 查询+评分现算（kb 类沿 F27 重扫原文、radar_signal 取 meta 分级）+ drafted 由正稿 frontmatter.source 推导（discovered.json 读侧兼容，收编视图零写入；CLI discover_draft 记录保留——CLI 命令族零变更，专门快照断言 test_discover_cli_snapshot 逐字节对拍）；分诊三键窄门/删除两步 confirm+连坐声明（/api/materials/triage|delete）
  - **F57 加工动作 M0（本期飞轮关键：AI 只起草，人工采纳才落库）**：TASKS 增 `refine` 键（ai route/检查自动扩列）；services/refine_service——chat(task="refine") 摘要**同步预览零落盘**（不建 job：job result 持久化即预览留痕，违反「拒绝即消失不留痕」；prompts.d/refine.txt 覆盖级联+{{material}} 插槽）；人工「存为素材」adopt 落 type=derived（provenance.chain=[{from_id,op:"summarize"}] 血统只由采纳写入、license+license_note 继承源素材、origin.source_id 指回、uri=refine://<源id>/<ts>/<正文指纹> 同秒多采不撞幂等）；/api/action/refine 两形态 confirm 全局闸门+密钥零回显（AIError 面经 _error_payload 脱敏，测试锚定 api_key=*** 形态）
  - **F53 源连接**：GET/POST /api/sources（清单+素材计数/注册 upsert——dir 必带 config.path、kb 必带 config.root、radar_hub 回环钉死拒收）+ /api/sources/verify|enabled（健康三态 unknown|ok|down 显式回写，无自动轮询）
  - **F58 构建器**（M3）：ui.tmpl.html+ui.views/ 五视图拆源+ui.css/ui.js 经 scripts/build_ui.py 合成+保守压缩（注释/尾空白/空行折叠，字符串字面量零触碰对拍）；F58 实测回收 1,031B，M3 六项交付后产物 145,820B 超 136KB 门 6.5KB→主会话裁决 dwfq-81969dd9-1 扩门 144KiB 一次到位（宽授权间接追认：用户 2026-11-15「裁决都可以通过」，逐项明示待用户；锚定防回涨）；**M4 未接 UI 按钮（素材详情「AI 摘要」仍占位 toast）——产物余量为 0，接线须再裁决字节预算**
  - **迁移三件·真实环境执行**（M4）：kb_sources.json 级联→sources.json 固化（真实 ~/.musespiral 已落盘，root=docs/ai-knowledge-base+子源表）；discover_stars.json→triage.starred（真实环境星标空集，0 迁移）；P19 星标端点 /api/discover/star 改读写 materials（契约形状不变，旧文件停写）；两轮连跑幂等断言 PASS（第二轮零写入、旧文件 discovered.json/kb_root.txt 字节零变化）；radar-hub 只读探针实测（health ok/10 线/embedded 产物可达）
- **第十七期 F44-F45 AI 双柱**（2026-11-15，裁决⑦落地，950 测试绿 / ui.html 零增量 102,617B）：
  - **F44 风格档案全任务注入**：habits_inject 语义扩展为 style 块（habits 摘要 ≤12 条 + 新增 `~/.musespiral/style_samples.md` 用户范文选段 ≤3 段冷启动基线；恒定 `<!--style-->` 边界标记）；注入消费面从 rewrite-only 扩到**六生成任务**（rewrite/adapt/title/digest/annotate_rewrite/discover_suggest，位置统一在任务指令之后）；两资产全无不注入不报错；`musespiral style init` 从已定稿抽段或生成模板
  - **F45 供应商无关保障**：`musespiral ai check [--task][--profile]` 逐任务最小真实请求（走 chat 流式/超时/降级，仅 stdout 不落盘）汇总任务×档案×通/不通+错误分型；**方言守门**进 `tests/test_architecture.py`（prompt 组装点目录递归+点名文件扫真实树，禁 gpt/glm/qwen/claude/deepseek/gemini 字样，违规样本自证真拦截）——**守门落位 high 修复实证**：初版落 conftest 不被默认收集（`pytest -q` 收 0 例），修复迁 test_architecture 后默认收集 6 例+真实树扫描+注入即红
  - **真实演练实证（裁决⑦首次机器验证）**：ai check 全任务真路由冒烟通（rewrite/adapt/digest/… × monk 各 ~2s）；title 双档案切换 `--profile monk` 与 `--profile monk-fast` 两通——「换供应商不改代码」成立
  - **low 六项清偿**：L1 cover 版本池文案（残留 title --apply/cover docstring/edit_actions 三处另记）/L2-L3 运营底盘正典措辞对齐实现/L4 platform_cmds 前置查 root 向上探测修正（嵌套布局漏查）/L5 快照注记/L6 title AI 降级不可达端点零 mock 用例
- **第十六期 F41-F43**（2026-11-15，两组并行 + 集成收口，908 测试绿 / ui.html 零增量 102,617B）：
  - **F41 stats 接口迁移**（裁决③落定，F17 遗留「迁移待裁决」就此关闭）：`stats --sync` POST 端点 `getarticletotal`→`getarticletotaldetail` 直接替换零双轨；官方契约 2026-11-14 核实——日期范围仅支持 1 天（begin==end）、end_date 最大昨日、每篇仅统计发表起 30 天、数据存储起始 2025-11-01；响应三形态防御摊平（新 `detail_list[]` 嵌套/旧 `details[]`/扁平），字段「旧名优先、新名（人数口径 read_user 等）兜底」双读、缺失恒 0 不虚报；真机返回形态待批次④b 收敛
  - **F42 平台扩展（掘金+B站专栏）**：PLIMITS 唯一事实源补 juejin（标题≤100 字/封面 1600×900）与 bilibili（标题≤80 字/封面 1600×1000/≤5MB）；registry 两平台 route=manual_pack；adapt/pack/check/banned_words/title/cover 消费面随表扩列；浏览器流 juejin/bilibili 骨架 + 选择器 YAML 外置（待真机批次④校准）；flows 平台集与 registry 对拍锚定（kuaishou 防回潮断言，tests/test_uploader_browser.py）
  - **F43 编辑级版本回滚**：版本池单一持有者 `infra/storage/filesystem`（`<article>.md.bak.<YYYYMMDD-HHMMSS>` 秒级命名、滚动保留 5 份 `MUSESPIRAL_BAK_KEEP` 可调、旧无时间戳 `.md.bak` 读侧兼容恒排尾部）；Studio 批注保存/封面写回/`title --apply` 三处写回统一入池；`musespiral restore` 列版本 + `--apply N` 恢复（当前版先入池——恢复可再恢复）
  - **集成收口**：cli.py 注册 `restore`（F43 注记）；快照基线只增不删扩展（restore 条目 + root 新行列宽 11 不变）+ cover `--platform` 扩列 `juejin|bilibili` 实测捕获；`platform list` 七平台（5+2）实测；README 已知限制②③/架构简图/选择器路径/cookies 表随迁更新（六平台、getarticletotaldetail、`musespiral/browser/selectors/`）
- **真机批次·②公众号 API 全链收官**（2026-11-14，账号「VV写字的地方」= 个人主体·暂未认证订阅号）：
  - **publish 真跑成功**（20:17）：token→封面/正文图上传→建草稿全链通，`draft_media_id=hIe7Ii…`（后台草稿箱可见，人工点发表即终发）；`~/.musespiral/publish_log.jsonl` 首条真实记录 + token.json 缓存落盘
  - **出口 IP 池判例**：PolessVPN TUN 国内直连出口为**池化逐连接轮换**（实测 117.28.97.22 / 59.61.71.190 交替）——白名单只卡 token 端点，**token 到手后整条链路不再查 IP**；40164 时重试即可命中白名单 IP（publish 重试首把即中）。长效解=VPN 把 api.weixin.qq.com 加入代理规则（出口恒为已加白 104.128.72.41）
  - 权限面：草稿箱 `draft/count` ✅ / 素材 `add_material` 权限通（探测体报 40113=已过权限层）；发布 `freepublish` ❌ `48001`——个人未认证账号无发布 API（**账号能力边界**），`submit` 永久不可用→终发走后台人工点击（与红线天然一致）
  - 小债（P14 顺手清偿候选）：publish 建草稿成功后自动置 `published` 与状态机冲突（draft→published 被拒、WARN 引导先 reviewed）——publish 语义=建草稿，自动置位应改 `reviewed`；Studio 演示 fixture 行（root publish_log 2026-11-11 demo）在 F36 周历设计时须排除
- **第十三期 F31-F34 定稿生产线**：封面四路线（title-card 双路径/from-cards/from-poster/from-image；非 mp 平台封面只落图不写 frontmatter，pack 探测优先 `cover.<platform>.png`）+ 平台封面规格表落 PLIMITS（cover_w/cover_h 唯一事实源：mp 900×383 / xhs 1242×1656 / douyin 1080×1440 / channels 1080×1080 / zhihu 豁免）+ `musespiral title` 多候选优选（镜像 digest 范式，TASKS 增 title，--platform 字限过滤）+ 违禁词 WARN（内置表∪用户表，标题行入扫、围栏代码豁免）+ `check --platform` 平台预检（图数口径=pack 语义）+ 五命令批量 nargs=-1（单文件逐字节兼容，聚合退出码）——814 测试绿，ui.html 零增量
- **F35 文章库备份**（独立先行切片）：`musespiral backup` 打包 articles root + ~/.musespiral（除 cookies/）为带时间戳 tar.gz 并轮转（--keep 默认 5）；首备份已落 ~/musespiral-backups/

### Changed

- **项目改名 mdpub → musespiral（独立开源）**（2026-11-21，用户命名裁决：Muse（灵感女神）+ Spiral（螺旋上升的打磨闭环）；全量改名——包目录 mdpub/→musespiral/、模块目录 modules/mdpub→modules/musespiral、环境变量 MDPUB_HOME→MUSESPIRAL_HOME、状态目录 ~/.mdpub→~/.musespiral、CLI 命令/plist label/文档引用同步；360 个文件自动改名+4 处手动修复（paper-ink.css vendor 锚 2713→2718、cli_snapshot cover 快照 CliRunner 重新生成、scan_probe/studio_screenshot 脚本路径、pyproject license 改 PEP 639 字符串格式）；2875 passed / 1 skipped 改名前后测试数一致；**独立开源仓库已推送 github.com/SeekerGalahad/musespiral**（MIT / 12 topics / 524 文件 / 7.7MB；推送前安全审计：零硬编码密钥、零真实路径、零凭据文件））
- **开源准备**（2026-11-21；README 重写 180→230 行——开篇「开源的内容流水线」、三个核心差异（时间戳锚/AI 产物默认建议/飞轮闭环）、插件系统章节、与竞品关系、五条设计原则+Alpha 状态声明；CONTRIBUTING.md 新建（两条硬规则：禁 AGPL/GPL+AI 能力必须配裁决）；.gitignore 排除构建产物与本地凭据；隐私路径清理 4 处测试代码 /Users/wagic→/home/user；2875 passed / 1 skipped）
- **M3 按视图拆分——首屏 286KiB→137KiB，体积门结构性约束解除**（2026-11-19；触发条款强制执行（手写 assets 367,766B / 触发线 368,640B 仅余 874B）；ui.js 源加九视图边界标记（// @view: // @endview），build_ui.py 按标记拆产物：core.js 55,213B（工具/路由/状态/命令面板/toast/jobs/ensureView）+ assets/views/*.js ×9；`core.ensureView(view)` 按视图懒注入 `<script>`（幂等）；死 CSS 清理；分层锚替换单文件 208KiB 锚——core ≤160KiB / 单 view ≤40KiB / 总量 ≤380,000B + 首屏 ≤240KiB；实测首屏 140,444B=137.2KiB（拆分前 ~286KiB，**-52%**）/ 手写总量 323,203B；修拆分过程引入的哨兵段倒置（__IM_END__ 错移 material 尾部致 node 行为测试 8 红）+ 五个测试文件源锚改读 core+views 合并面；2526 passed / 1 skipped）
- **服务层重构——compose 六簇 + actions 六域**（2026-11-19；compose_service 1734 行 → compose/ 包六簇（store 385 / prompt 204 / summary 348 / generate 400 / outline 315 / characters 147）+ 50 行门面 re-export 全部 71 个原定义（符号集对拍零缺失，studio 调用面零改动）；actions.py 904 行 → handlers/ 六域（compose/materials/article/platform/discover/assist）+ 63 行注册表；契约锁 GET 42 / POST 62 未变、架构门 28 断言全绿；顺带修 M3 遗留两个真 bug：DNAV 曾在 design 视图块内（未访 #design 前 ⌘1-7 视图外全失效）、loadAiMeter 曾在 sources 块内但 #ai-meter DOM 在 settings（AI 用量条永不渲染）；2526 passed / 1 skipped，每模块 ≤400 行）
- **M1 前端多文件化·构建器双产物 + 静态服务面**（2026-11-18，正典=《musespiral-前端多文件化设计-2026-11-18.md》§二~§八；**红线级变更，用户 2026-11-18 已裁决**：体积门 13 次扩门的根因是「零依赖单文件交付物」的形式约束 vs 功能持续增长——多文件（本地 assets/ 相对引用）仍是零外部依赖、仍可离线，破的只是「单文件」形式。基线 2217 绿+1 skip → **2226 绿+1 skip（+9：test_build_ui 15→25 用例）** → 复核修正轮后 **2242 绿+1 skip**（+16：build_ui 25→40 参数化/回归锚 + e2e +1）；skip 为 test_media_gen 既有降级分支用例）：
  - **构建器双产物（`scripts/build_ui.py`）**：源组织零改动（ui.tmpl.html/ui.views/ui.css/ui.js 仍唯一源码）→ 双层产物：①`ui.html` 壳=tmpl 骨架+八视图 HTML 内联（F58 纪律 HTML 零压缩）+首屏引用（head 第 7 行 `<link rel="stylesheet" href="assets/core.css">`、`</body>` 前 `<script defer src="assets/core.js"></script>`）；②`assets/core.js`=ui.js 两段 IIFE 各自 `compress_bytes` 后原序拼接、`assets/core.css`=ui.css 压缩全量。`render()`/`render_core_js()`/`render_core_css()` 三个纯函数，无时间戳/环境量；`_write_if_changed` 内容不变不写（保 mtime 防 git 抖动）。
  - **静态服务面（`studio/assets.py` + `studio/server.py`）**：`GET /assets/<rel>` 走 server 层特判（与 `GET /` 同层——静态文件非 API 面，且 ETag 304 需读 `If-None-Match` 请求头，不进 `_get_response` 的 `(ctx,path,query)` 签名）。安全四门=①root 边界（复用 `_resolve_file(_STUDIO_ASSETS_DIR, rel)`：绝对路径/NUL/`../` 穿越 400）②后缀白名单仅 `.js`/`.css`（`_ASSET_TYPES`，svg 恒拒——同源脚本执行面，与 `_STATIC_TYPES` 不收 svg 同理由）③ETag=mtime_ns+size，命中回 304 空体 ④未命中 200 + `Cache-Control: no-cache`（每次 revalidate，改完立即生效）。产物目录按包位置解析（`Path(__file__).resolve().parent / "assets"`）——仓库开发态与 pip 安装态都是磁盘真实目录。
  - **体积账（实测，构建双跑 sha256 一致后 `wc -c`）**：壳 **39,339B=38.4KiB**（tmpl 11,709B + 八视图 HTML 28,636B 为物理下限）+ `core.js` **193,303B=188.8KiB**（源 ui.js 208,738B，压缩率 92.61%）+ `core.css` **57,769B=56.4KiB**（源 ui.css 61,069B，压缩率 94.60%）= 合计 **290,411B**（vs HEAD 单文件 290,368B，**+43B**=两个 asset 引用标签替换掉内联块的净差）。M1 三锚=壳≤48KiB / assets 总量≤400KiB / 单文件≤208KiB + **触发条款硬门**（单文件触及 200KiB 或 assets 总量触及 360KiB → 强制启动 M3 按视图拆分，不得再放宽锚值；`test_m3_split_trigger_watermark` 机器强制）。防回涨双锚=壳 39,339B / assets 总量 251,072B。
  - **正典预估被实测证伪（估算偏低第四次判例）**：§二原估「壳 ~15-20KB / core.js 压缩后 ~110KB」——实测壳 38.4KiB、core.js 188.8KiB（沿 E1-E3 偏低 5 倍 / F72 偏低 ~1 倍 / R4 #books 偏低 3 倍之后）；已回写正典 §二 ※勘正与 §六/§八锚值。
  - **测试锚改造**：`test_build_ui.py` 15→25 用例（三锚+触发条款+防回涨双锚+/assets 静态面五用例：200 逐字节一致、Content-Type、`../` 穿越 400、后缀白名单 svg 404、ETag 304 往返、壳→assets 冒烟；+ 打包契约一条：package-data 必须递归 glob）→ 复核修正轮后 **40 用例**（+13 零外联参数化 + 1 反向 + 1 嵌套目录回归锚）；`test_studio_ui.py` 引入 `_source()/_js()/_css()` 分文件读取 + 合并视图助手（`_shell_js`/`_js_css`/`_shell_css`/`_shell_js_css`），零外联门升级为**壳+assets 全扫**且新增「所有 `<script src>`/`<link href>` 必须是 `assets/` 相对路径」（防被改成 CDN，与构建期 `render()` 内 `_TAG_REF_RE` 断言双保险）；`test_studio.py`/`test_studio_ui_wiring.py` 断言域同步扩到壳+assets。
  - **打包**：`pyproject.toml` package-data 增 `studio/assets/*`（**探针实测**：该 glob 只收一层，M3 的 `assets/views/*.js` 嵌套层会漏装；已改 `studio/assets/**` 并实测嵌套文件随 wheel 发布）。wheel 实物核验（`pip wheel` + 解包）：`musespiral/studio/ui.html` 39,339B、`assets/core.css` 57,769B、`assets/core.js` 193,303B 三件齐；临时 venv 装 wheel 后 `GET /`、`/assets/core.css`、`/assets/core.js` 全 200，`/assets/../ui.html` 400。
  - **零外联**：壳+core.js+core.css 全扫 `http://|https://` 0 命中；壳内引用恰为 `["assets/core.css", "assets/core.js"]` 两条。
  - **复核修正轮（2026-11-18，五项，均为「门本身的缺陷」而非功能缺陷——产物字节零变化，修复前后 sha256 完全一致）**：
    - ① **体积四门嵌套失明（high）**：`_assets_files()` 用 `iterdir()` 只枚举 assets/ 顶层。注入 `assets/views/big.js`(1MiB) 实测：枚举仍只回 2 个顶层文件、计得 2,048B（真实全树 1,050,624B），**400KiB 总量 / 208KiB 单文件 / 200KiB 与 360KiB 触发条款四门全部 PASS 漏报**——而 M3 的计划形态恰是 `assets/views/*.js`，门在最需要它的那一刻失明。改 `rglob("*")` 递归 + 回归锚 `test_assets_budget_gates_cover_nested_dirs`（探针复测：四门转 FAIL，正确拦住）。
    - ② **零外联「双门」实为单一子集（medium）**：构建期 `_TAG_REF_RE` 与产物面正则都只认「双引号 + 小写属性名」。13 样本对拍：修正前 **7 种违规形态漏过**（单引号 https / 无引号 https / 大写 SRC / 单引号绝对路径 / 无引号相对 / 无引号协议相对 / data:）——其中 2 种连产物面的 `https?://` 回退也抓不到。两处现共用同一 `_tag_refs` 口径（标签级扫描 + 属性级提取，引号三态双/单/无 + 属性名大小写全覆盖，同标签多 src 全取），新增 13 参数化用例 `test_zero_external_gate_rejects_all_ref_forms` + 反向 `test_zero_external_gate_accepts_the_real_shell`；复测 **13/13 双门全红，漏报 0**。
    - ③ **触发条款余量与「无体积焦虑」自相矛盾（medium）**：正典 §七 原写「M1 完成后门约束即解除——D1-D8 可直接落地无体积焦虑」，但实测 core.js 193,303B 距 200KiB 触发水位**仅余 11,497B**，而 D1-D8 历史估算区间正是 8-15KB——落上半段即触红强制 M3。已改为三维预算表（壳 80.0% 已用/余 9,813B；core.js **94.4%**/余 11,497B；assets 总量 68.1%/余 117,568B）+ 明确行动序，并把「无体积焦虑」重述为「不必再做扩门实证+用户追认，但仍须按三维核算」。
    - ④ **验收 #5 的 e2e 归属记错（medium）**：正典称「八视图可达+⌘K 开关+jobs 下拉+toast 容器；e2e 10/10」，但套件实测只走 publish/sources/material/compose/insight/settings **六条** hash（`grep -n books tests/e2e/` 零命中），命令面板**零覆盖**（`grep -n cp-input tests/e2e/` 零命中）。功能面当时确无缺口（独立 playwright 探针八视图全可见、⌘K 开/Esc 关、0 pageerror），但结论归属错了。已补真覆盖 `test_eight_views_reachable_smoke`（八视图逐 hash=section 可见+导航高亮+可见视图数恒 1，+ #article 深链，+ ⌘K 开/Esc 关/输入框聚焦，+ 零 pageerror），并做**红绿对拍**（禁用 `server.py` 的 `/assets/` 路由 → 该用例实测 red，恢复后 green），正典 §八 #5 改为分「套件覆盖 / 手工探针补验」两层如实记。
    - ⑤ **分域读取悄悄窄化了否向断言（medium）**：M1 把 `test_studio_ui.py` 的断言域拆成 `_source()/_js()/_css()`，其中 **32 条 `"X" not in src` 从「全产物」窄化成单一产物**（如 `'已停止跟踪'` 只读 `_js()`、`'.nav-tab'` 只读 `_shell_css()`）——退役文案/旧类名若以字符串形态回流到未被读的产物即不再被抓到；另发现旧 `"<link" not in src` 断言随改名被删。修法：**正向断言保持分域（更精确）、否向断言一律回到 `_all()` 全产物并集**（=单文件时代的等价语料），`"<link"` 由「壳内 link 标签数恒为 1」承接。核验：HEAD 37 条否向断言 → 现「`not in src` 3 条 + `not in all_src` 32 条」，**收窄残留 0**；32 条的字面量在当前并集语料里出现 0 次（即当前全部真成立，不是靠窄域装绿）。抽查 3 条正向断言确认为「改读点非放宽」（`renderFunnel` 函数体在 core.js；`/api` 字面量集合 js 域 == 全产物域，差集双空；token 逐值等式不变）。
  - **复核修正轮后的实测**：全量 **2242 passed / 1 skipped**（skip 同前）；`test_build_ui.py` 25→40 用例；e2e 10→11 用例（11 passed）；构建双跑 sha256 与修正前**逐字节相同**（修复只动门，不动产物）。

- 差距分析正典：`docs/项目方案/musespiral-差距分析与第十三期展望-2026-11-14.md`（四镜头 26 项矩阵/不做清单七项/待裁决六项）+ `musespiral-定稿生产线设计-2026-11-14.md`（十三期单期正典）

### Fixed

- **许可证合规——移除 ebooklib AGPL 依赖 + 许可证机器门 + 补 LICENSE**（2026-11-21，商业开源阻塞项：ebooklib AGPL-3.0-or-later 第 13 条网络条款要求任何网络服务开源全部源码，堵死 SaaS 化/闭源商业版/私有部署销售三变现路；EPUB 改纯标准库解析（zipfile 读 container.xml→OPF manifest+spine→ElementTree→script/style 整块剥离→章节标题落 ##，约 130 行），真实样本对比 CORE-The-Economy 43MB：ebooklib 154 章/2,012,013 字符/数秒 vs 标准库 **155 章/2,070,977 字符/0.1 秒**；依赖声明 [pdfplumber, docx, ebooklib, bs4]→[pdfplumber, docx]，测试夹具 real_epub 改 zipfile 手工构造（测试依赖同样不留 AGPL）；新增 tests/test_license_compliance.py 5 测试——扫全部 70+ 依赖元数据 AGPL/GPL 红灯（LGPL 允许）+ ebooklib 具名回归锚+三条反向验证；补 LICENSE（MIT）+pyproject license 字段；2870 passed，可自由选择任何许可证商业开源）
- **M3 跨视图函数错位——复核修 2 medium + 专项 36 处全清，no-op 占位符归零**（2026-11-20 两批；复核批：独立复核员交叉比对「函数定义块 vs 消费点视图」发现系统性缺陷——部分函数随定义搬走而消费点在另一视图，直入该视图捕获到 core.js 的 no-op 占位符静默失效；已修 2 处 medium（mediaVerify 真身在 @view:sources 消费点在 settings——设置页「验证」按钮点击无反应；matIngest 真身在 @view:material 消费点在 sources——源中枢「重新采集/全部采集」直入无效）+5 处 low 备案；专项批：检测器 scripts/audit_cross_view_deps.py 从 ui.js 源解析找出 **36 处**（远超台账已知 5 处，其中 29 个带 no-op 占位符必静默失效），utils 9 个移回 core、view-owned 27 个补真实现或调用守卫——复跑跨视图 DepItem=0、占位符 12→0，整个 no-op 占位符机制消除；两道机器门上线（跨视图错位门+契约锁对拍门——前端 CONTRACT_PATHS 每条必须被后端路由表接住，防「前端永远调 404」被判绿）；台账 A 类 5 项+D-1 全部闭环；2718 passed / 1 skipped（+6））
- **article-writer 标题与分段——真素材全链暴露的两处可读性缺陷**（2026-11-20；①标题是硬截半句：降级路径直接用 range.label（key-segment 从正文前 32 字截的摘要）当标题→「## 1. 大家好,我们从第一页开始,屏幕上最显眼的是这篇论」——加 `_heading_from_text()` 按句读断，判据用「label 是否正文前缀」而非长度（实测 label 截 32 字既没顶 40 上限也无省略号，长度判据失效，而截断产物必然是正文开头子串）；②长段不分段：正文 `''.join()` 把整段转写拼成 300+ 字巨块→用 \n\n 连接 segment（segment 本身就是一句话/一个意群的边界，最忠实原音）；真素材验证标题「## 5. 重点请关注动词making」等、每句独立成段；21 个 PL-6 测试仍绿）
- **transcribe 两处真机修复**（2026-11-20；①PyAV 19 兼容断裂：faster-whisper 1.2.1 decode_audio 调 `av.open(..., metadata_errors='ignore')`，PyAV 19.0.2 不接受该关键字 TypeError，降 faster-whisper 旧版同样报错→ffmpeg 已抽出 16kHz mono PCM 后直接 numpy 读成 float32 传 `model.transcribe(audio)`（原生支持 ndarray），绕开 av 解码还省一次重复解码（真素材 lecture.mp4 513.3s→214 段/152s 完成 3.4× 实时，avg_logprob -0.12~-0.07 低置信 0/214）；②模型探测覆盖实际下载仓库：`WhisperModel('large-v3-turbo')` 按插件指引预下载 1.5GB 落盘仍报「模型未就位」——探测只查 Systran/faster-whisper-<ref>，实际下载 mobiuslabsgmbh/faster-whisper-large-v3-turbo→`_WEIGHT_REPOS` 覆盖三家（Systran 官方/mobiuslabsgmbh turbo/deepdml ct2）逐个探测命中即就位，零网络不变（真素材 513s→147s 完成 3.5× 实时，229 段 zh，avg_logprob -0.07~-0.13 低置信 0 段））
- **G-T2×G-T4 集成修复批（5 项缺陷闭环）**（2026-11-19，来源=集成接线轮探针复现；基线 2397 绿+1 skip → **2405 绿+1 skip（+8：`tests/test_compose_outline.py` 5 例 + `tests/test_compose_rolling_summary.py` 3 例）**；红绿对拍=7 个新用例对修复前代码全红、修复后全绿）：
  - **【高】大纲模式采纳合并全部展开轮次**：`adopt` 按 `outline.json` 是否存在 expanded 节分叉——大纲会话按轮序合并**全部轮次**（每节展开=一轮增量节内容，正典 §三流程终点是「出全文」；旧实现只取末轮 → 三节全展开全 keep 后正稿只剩末节，探针实测 SEC1/SEC2 丢失）；任一轮整轮未裁决 → 可读拒绝（块级人工红线不变）。普通 compose 会话「末轮整稿重写」语义不变。契约 §3.12 增「采纳合并语义」条。
  - **【中】会话元数据写路径串行化**：新增 `compose_service._serialized` 装饰器（per-slug RLock，读-改-写全程持锁——含 AI 调用在内），施于 generate/adopt/expand/大纲写/素材池写/摘要刷新与手改全部写路径——session.json 整份覆写单文件真值的「丢失更新」类缺陷闭环：修复前探针实测①adopt 后台摘要线程覆盖飞行中的用户手改②generate 与刷新并发丢摘要/丢轮次。原 `_ROLLING_LOCKS` 并入（锁移入 refresh 内部，语义不变）。
  - **【中】prompt 插槽单遍填充（`_fill_slots`）**：模板一遍扫描填充，值内残留的 `{{token}}` 保持字面、不再被后续插槽二次消费——摘要/方向是可含花括号的自由文本面（旧逐键 replace 判例：手改摘要「见 {{draft}} 与 {{decisions}}」被替换成「见 （空——首轮创作） 与 （无——…）」；大纲 direction 写 {{prior}} 同律）。build_prompt/outline_generate/expand_section 三处组装点统一。
  - **【中】prompts.d 覆盖键接线**：`compose_outline` / `compose_expand` 两键实际生效（此前 compose_service.py 注释承诺覆盖级联、实现却用硬编码模板，探针 OUTLINE override applied=False）——outline_generate/expand_section 经 load_override 消费，缺文件回退内置。
  - **【中】大纲行标记剥离精化**：新 `_OUTLINE_MARKER_RE` 只剥列表记号（`-`/`*`/`•` 或「数字+[.、)] 且不紧跟数字」，容忍一层嵌套）——旧 `lstrip("-*0123456789.、 ")` 整字符集剥离会把数字开头标题吃掉（判例：「3 条铁律」→「条铁律」、「2026 年展望」→「年展望」、「1.5 倍增长的陷阱」→「倍增长的陷阱」；中文序号「一、引言」历来不受影响故测试未暴露）。
  - **复核**：G-T2×G-T4 全链真机冒烟（真实 Studio 服务+真实 chat 客户端→本地 SSE 桩）11/11 复绿，S9 `merged=6` 证实三轮块并入正稿；契约文档 §3.12 增「采纳合并语义/覆盖级联」两条、§3.13 增「并发面」条并升级「prompt 注入」条（单遍填充）。
- **R0.5 书源导入实弹修复（X1-X4，真实样本驱动）**（2026-11-18，正典=《musespiral-书源功能架构设计与分期规划-2026-11-18.md》R0.5 节；背景=R0 合成 JSON 只证 happy path 的教训——aoaostar `sources/` 实弹扫描 19 包 9060 源，309 条缺 url 的「脏源」实为**非书源类型包**（主题/TTS/净化/排版混放），且主流包 7-20MB 超 2MB 门；基线 2242 绿+1 skip → **2261 绿+1 skip**（+19=新增 `tests/test_booksource_real.py` 15 真样本用例 + fetch/importer/service/studio 四文件扩 4；skip 仍为 test_media_gen 既有降级用例）：
  - **X1 六类型识别+脏源跳过**：新建 `core/booksource/classifier.py`（L2 纯）——`classify_payload` 六类判定（bookSource/theme/tts/replace/layout/unknown，特征键表与真实包对齐：bookSourceUrl / themeName+accentColor / contentType 含 audio 或 id+url+name 三键齐 / pattern+replacement / ruleArticles+singleUrl）；`importer` 两级判定=①包类型先分类，非书源包不抛错返回 `{kind, message}` 类型化可读提示（「这是主题配置包…可在『阅读』APP 导入」，exit 0 不冷漠拒绝）②包内逐条校验，缺 bookSourceUrl 跳过进 `skipped:[{index, reason}]` 不再整批拒绝，仅「bookSource 类型且全部条目无效」才整体 raise；service/CLI/Studio 三面透传 kind/skipped。
  - **X2 大包拉取 2MB→64MB+流式落盘**：`infra/booksource_fetch`——上限 2MB→64MB（主流包 7-20MB 实测），`resp.read(CHUNK)` 64KB 流式循环**边读边写临时文件**（不再整包进内存），超限截断拒收照旧；https 强制/30s 超时/#requestWithoutUA 语义不变。
  - **X3 dupUrls 计数+apply 去重透明**：`import_preview().counts.dupUrls`=包内同 URL 重复条数；`import_apply` 返回增 `stored`（去重后实际落库数，同 URL 保留最后一条）/`deduped_from`（落库前选择条数）——消除「预览 3906 落库 2583」预期落差。
  - **X4 CLI 文件入口+过滤三轴**：`musespiral booksource import` 增 `--file PATH|-`（20MB 级大包只能走文件；`-` 读 stdin；gb18030 回退解码）+ `--filter KW`（名称/URL 包含）/`--group KW`（分组包含）/`--status new|update|latest` 三轴过滤防大包刷屏，过滤态 apply 只落匹配条目。
  - **真样本夹具**：`tests/fixtures/booksource_samples/` 六包——71e56d4f（22 源干净）/3bb7b751 脏子集（前 50+index 25 插 {}）/39c60133（主题）/856adf0e 前 5（TTS）/3f067eb2（净化）/9955b83c（排版），一次性从 gitignored 克隆仓 `repository/musespiral/legado-aoaostar/sources` 拷贝/构造（源仓不入库；六夹具与源仓逐包 `==` 对拍验证）。**tests/ 外全链实测**（隔离 MUSESPIRAL_HOME 驱动已装 CLI）：22 源 --file→apply→list 22 / 脏子集 50 成功+skipped 1+dupUrls 与数据真值一致 / 主题·TTS 可读提示零落库 / 三轴过滤输出全对；Studio 冒烟 make_server 真机 POST /api/booksource/import（confirm 闸门）真实 22 源文本→预览含 kind/skipped/counts.dupUrls 且 import_apply stored=22。
- **P0 修复：发布链正文图零上传**（真机②首跑曝出）：解析器按设计**不产 image 块**（行内图嵌段落文本，`parser._BlockCollector.image`），而 publish_flow 按 `blocks type=="image"` 找图恒为空 → 任何带图文章真发布零上传、本地 src 残留被微信剥掉（草稿无图）。修复=publish_flow 改从渲染 HTML 收集 `<img src>`（与 render_checks 同源正则，去重保序、mmbiz 前缀跳过）；旧测试喂合成 image 块掩住断裂、另一测试把 bug 锁成「预期语义」——两测试改为真实解析形态+mmbiz 跳过用例。**修复后真跑验证：新草稿正文 1 张 mmbiz 真图、零本地残留**。判例：合成构造的测试必须与真实解析形态对齐，真机首跑是唯一照妖镜
- 3-2 趋势截断热修：`_stats_payload` 透传 recent_n=120（renderTrend 逐事件计数，默认 10 截断致单平台 >10 条少柱）

## [0.4.0] - 2026-11-13
- **F25 多提供商 AI 路由**：ai.json v2 档案制（default/profiles/routing，v1 向后兼容）+ `ai.chat()` 统一入口收敛四消费方（adapt/digest/factcheck/annotate_rewrite 不再各自拼 URL）+ `ai config --profile` / `ai use` / `ai list` / `ai route` 四 CLI + /api/health 补 default/profiles + 本地 Ollama 空 key 支持（configured=base_url+model）——552 测试绿

- 验收修复批：Studio e2e 首次真跑全绿（修复轮九压缩引入的 `QA=document.querySelectorAll` 裸调用 Illegal invocation，改 `.bind(document)`）、poster 输出存在即拒绝覆盖（与 adapt/pack/cards 同纪律）、cards 文章路径导语代码块/h3 与变体首段余文不再静默丢失、poster 光栅 `_offline_route` 拦截外域请求（不触网红线执法）


第十期视觉多形态（正典：`docs/项目方案/musespiral-公众号图文自动化设计.md` §十八——模板/光栅分层：模板层纯本地全测，光栅层 lazy Playwright 复用 `uploader_browser.session` 的 BrowserNotInstalled 模式，未装浏览器时 `--html-only` 出 HTML 并给安装提示）：

- **F22 小红书图文卡**：新包 `musespiral/cards/`（templates 三型卡纯内联 CSS 吃 themes 色板 / compose 切卡 / raster 逐卡截图）+ `musespiral cards` 命令——切卡规则细则：变体路径（adapt xhs 产物）空行分段、首段钩子句做封面副标、每 1-2 段一卡（>120 字超长段独占）；文章路径 h2 切节、节标题即卡标题、>6 节反复合并相邻短节；共用卡数 3-10（<3 补足、>10 合并尾部）、标签 >6 截前 6；卡规格 3:4（1242×1656）默认 / 4:5 可选；pack --platform xhs 探测 `.cards/` 整组 PNG 入物料包 images-cards/
- **F23 长图**：`musespiral/poster.py` + `musespiral poster` 命令——1080 固定宽单列（头部大标题区 + 复用 Renderer 块渲染管线字号上调 ×1.2 + 文末标识区）；LaTeX/Mermaid 源码等宽呈现（零外部资源红线：不引 CDN，真公式排版列远期）；full_page 流式高度截图
- **F24 集成最小面**：cli.py 注册 cards/poster（--help 快照基线只增不删）；README 命令速览/功能概览补两行；版本收口 0.4.0；Studio 卡组/长图预览列第十一期（ui.html 46KB 零余量）
- 复核修复批：切卡内容保真三处——文章路径首 h2 前导语区代码块并入导语卡（原静默丢弃）、h3+ 小节标题文本并入所在节正文（原整块跳过）、变体路径首段钩子句余文并入内容卡流（原全篇丢弃）；poster 光栅层挂 offline 路由执法「光栅不触网」红线（外域 http(s) 请求一律中止，外域图片截图时不发起网络请求）

## [0.3.0] - 2026-11-13
- 复核修复批：SSRF 白名单加 `allow_redirects=False`+重定向目标复检（302 绕过实测拦截）、fetch slug O_EXCL 原子创建（并发同名不覆盖）、/api/health 逐数据源降级（损坏配置报「不可读」不再整体 500）


第九期运维可见性（正典：`docs/项目方案/musespiral-公众号图文自动化设计.md` §十七——读侧可见性而非执行权，配置写入表单/进程运维不进 Web）：

- **F20 环境健康面板**：`GET /api/health`（只读零新安全面；布尔与名称 only——凭证只报数量、AI 只报模型名、图床只报主机名，secret 值/凭证形态文本不进响应，泄漏哨兵测试守护）+ Studio 仪表盘顶部「环境健康」卡片（✅/⚠️ 分支；未就绪项旁只读 CLI 修复命令 `musespiral config set …` / `musespiral ai config …` / `musespiral imagehost config …` / `musespiral upload login …`）
- **F21 Studio 抓取入口**：队列页顶部 URL 输入框 +「从 URL 抓取」按钮 → `POST /api/action/fetch {url, confirm:true}` 建 kind="fetch" job（`store.KINDS` 预授权追加一词），job 内调 `sources.url_fetch.fetch_article` 在线路径，产物 `root/<slug>.md`（标题净化 `[\w\u4e00-\u9fff-]` 截断 40 字符、冲突 -2/-3 递增、全符号标题兜底 `fetch-<job_id>` 杜绝文件名穿越；status: draft 入队可见）；输入框下方固定低频提示（微信有频控；批量建议浏览器另存 HTML 走 CLI --html）
- **SSRF 域名白名单**：同一道门（`url_fetch.assert_article_url`——http(s) scheme / hostname 精确等于 `mp.weixin.qq.com` / 拒绝 userinfo）两处执法——Studio 提交期同步校验（400 不建 job）+ 在线抓取重定向逐跳（`allow_redirects=False`，3xx 手动跟随、目标不过门即拒且不发请求——防 30x 把请求导向内网/回环；Studio 是服务端发请求方，白名单把任意域的内网/本机探测面收窄到微信文章域）

### 运维收尾批（2026-11-13）

- 新增 `scripts/setup.sh`：一键环境（venv/依赖/自检，`--with-browser` 可选；bash 3.2 兼容）
- 新增 `deploy/com.wagic.musespiral-studio.plist.example`：Studio 常驻 launchd 模板（`--no-open` 场景）
- `musespiral studio` 新增 `--no-open`（常驻不弹浏览器；快照基线同步）
- README 新增「运维」节：状态目录清单/备份命令（cookies 排除策略）/故障排查表/常驻说明
- 仓库《AI工作流运维手册》登记本线章节（§九）与速览行

## [0.2.0] - 2026-11-13

第八期架构重构轮（正典：`docs/项目方案/musespiral-架构重构设计-2026-11-12.md`，R1-R9 四轮；行为保持红线=331 测试基线语义零变更，四轮各自独立提交点、可单轮 revert；收口时 481 测试绿）：

- **轮次一（R1+R2+R8）**：CLI 模块化——`cli.py` 拆 `commands/` 八命令文件、`--help` 输出快照锚定逐行对拍；Studio 拆分——`studio/` 包五文件（`make_server` 签名不变，ui.html 仅注释分区零功能变更）；产品化文档（README 五分钟上手/命令速览/架构简图/安全模型、本 CHANGELOG）。350 测试绿。
- **轮次二（R3+R4）**：Article 状态机与产物回链（`core/article.py`：draft/reviewed/published/archived 可缺省、adapt/pack 产物入 flags 回链队列卡片）；任务层 `core/jobs/`（jobs.jsonl 单写者追加、phase 进度、JobFailure 部分产物入库、失败重发）+ Studio `/api/jobs*` 任务面板与右上角标、`musespiral status` 命令、动作改走异步 job。421 测试绿。
- **轮次三（R5+R6+R7）**：图床抽象 `core/images/`（github/local/wechat 三 provider + `musespiral imagehost list|config`）；输入源抽象 `core/sources/`（markdown_dir/sqlite 迁入 + `url_fetch` 微信文章匿名抓取 → `musespiral fetch`，source_url 入 frontmatter）；Studio 编辑环节最小版（正文保存留 `.md.bak`、行级批注 sidecar `<article>.annotations.json`、按批注 AI 修改只产 `.annotated.md` 预览绝不覆盖原文）。478 测试绿。
- **轮次四（R9+版本门，收口）**：测试收口（E2E `pytest -m e2e` 需 `pip install ".[browser]"`、性能基线，R9 组交付）；产品收口——Studio 操作面板增「四平台一键生成变体」batch_adapt 入口（轮次二遗留 low#4：确认弹层 → job → 复用任务面板轮询/重发；ui.html 44KB 预算仅余 9B，先合并重复字面量回收 268B 后上限提至 46KB 并注明取舍）；README 命令速览补 status/jobs/fetch/imagehost 四命令对拍 `--help`；版本门 0.2.0（pyproject 与 `__version__` 同步，`/api/meta` version 契约锚定）。

## [0.1.0] - 2026-11-11 ~ 2026-11-12

一期至七期功能均在 0.1.0 版本内落地（版本号未随期次递增）。

### 七期 — 发布执行层与数据闭环（2026-11-12）

- **F16** 浏览器上传器骨架 `uploader_browser/`：Playwright lazy import（browser extra）、cookie 存 `~/.musespiral/cookies/`、选择器外置 `selectors/*.yaml`（channels/douyin/kuaishou/xhs）、`musespiral upload login|publish`（`--dry-run` 不起浏览器）；红线=发布按钮代码永不点击（AST 结构测试守护）。
- **F17** 发布数据回填 `analytics.py`：`stats --sync` 按官方单日窗口契约拉取阅读/分享数，jsonl 行内回填（字节级保留损坏行）；`getarticletotal` 官方已标注停维护，真机迁移目标待裁决。
- **F18** `theme learn`：从公众号文章 HTML（URL 或 `--html` 离线文件）频次归一学习配色/字号生成 `extends: default` 主题；样式值经正则白名单防注入。
- **F19** Studio 收尾批：错误脱敏升级（root 外路径打码）、`/api/meta` 端点、`scripts/musespiral_studio_screenshot.sh` 三视图截图冒烟。
- 收口：331 测试绿，三冒烟实测过。

### 六期 — Studio 本地工作台（2026-11-12）

- 三视图单文件前端（`studio/ui.html`，vanilla JS 零 CDN）+ stdlib HTTP 后端：队列/详情/仪表盘。
- API 契约（§15.2）：`/api/articles`、`/api/article[/html|/review]`、`/api/platforms`、`/api/stats`、`POST /api/action/adapt|pack|publish`。
- 安全门（§15.3）：仅绑 127.0.0.1、路径穿越防护、动作白名单 + `confirm:true` 纪律、错误脱敏、无 submit 接口。
- 开箱演示 fixture `tests/fixtures/studio_demo/`；落地时 273 测试绿，遗留 2 low 留 F19 承接。

### 五期 — 多平台发布层（2026-11-11 设计，2026-11-12 落地）

- **F12** 平台适配器框架 `platforms/`（base/profiles/registry/wechat）：公众号改造为首个 official_api 适配器，行为不变（改造线 207 测试绿）。
- **F13** 发布记录多平台化：publish_log 增 `platform` 字段（旧日志读作 mp），stats 按平台分组。
- **F14** 一稿多态 `musespiral adapt`：xhs/channels/douyin/zhihu 四平台文字变体（AI + 无 AI 降级，仅产出本地文件）。
- **F15** 物料包 `musespiral pack`：manual_pack 四件套（README/payload/checks/cover，含平台限制校验）。
- 遗留批修复：adapt 本地校验与文案对齐、stats 分组 recent 展示、公众号编排统一 `publish_flow`、pack 描述行取材、registry 补全四 manual_pack 平台。
- 收口：三~五期合计 217 测试绿。

### 四期 — 质量门 v2（2026-11-11 定稿，2026-11-12 落地）

- **F7** 审核材料修复（P0）：正文图片缺失 FAIL、preview 真图可见（静态路由）、LaTeX/Mermaid 检测 WARN。
- **F8** 对照审阅 `musespiral review`：原笔记↔文章双栏 diff 高亮单文件 HTML（纯本地）。
- **F9** AI 事实自检 `musespiral ai check-facts`：增量事实清单，AI 只标记不否决。
- **F10** 备选摘要 `musespiral digest`：三候选 + `--apply` 写回。
- **F11** 三期遗留 5 条 low：linkfoot 降级 WARN、habits 去重、data: 协议 WARN、WITHOUT ROWID 主键、`--from-db` 正文兜底。
- 遗留批（2026-11-12）：srcdoc 转义截断、`%00` 路径、货币与行内代码误报、publish 坏主题堆栈、digest 提示语、复合主键多行。

### 三期 — 数据闭环与主题引擎（2026-11-11）

- **F1** 发布数据闭环：publish/submit 落 `~/.musespiral/publish_log.jsonl` + `musespiral stats` 汇总（修「常量定义未写入」缺口）。
- **F2** 主题引擎：`extends` 继承深合并 + 用户主题目录 `~/.musespiral/themes/` + `theme new` 骨架 + 内置主题增至 5 套（+ember/mint）。
- **F3** 渲染级自动验收 `check --render`：外链残留/图片外域/封面比例/标签白名单。
- **F4** 外链脚注增强：微信内链豁免（mp.weixin.qq.com 可点）+ `linkfoot` 开关。
- **F5** 风格飞轮 v1：`ai learn`（底稿↔终稿 diff→habits.json）+ rewrite 提示词注入。
- **F6** SQLite/FTS5 笔记源：`notes list --db`（通用表/列映射，兼容 FavVault）。
- 测试体系从 0 建到全套（含存量化冻的 parser 图片崩溃 bug）。

### 二期（2026-11-11）

- `submit` 命令：freepublish 发表 + 状态轮询。
- 知识库直连：`notes list` 扫描本地 Markdown、`notes draft` 生成待审核文章。
- AI 辅助改写：`ai config` + `rewrite`（OpenAI 兼容接口，仅产出本地文件）。
- 暗黑模式：`--dark` 或 frontmatter `dark: true`，三套主题均含暗色配色。
- 风格学习/SQLite 直连/更多主题当时列远期 → 三期 F5/F6/F2 落地；`theme learn` → 七期 F18 落地。

### 一期 — MVP（2026-11-11）

- Markdown + frontmatter 解析；3 个内置主题（lapis/default/phycat）；Pygments 代码高亮；微信兼容 HTML 渲染（内联 CSS）。
- `generate` / `preview` / `check` / `publish` 四命令。
- Token 管理（stable_token + 缓存）；图片上传（正文图 uploadimg + 封面 add_material）。

---

一~二期首次提交 `242b2876`（2026-11-11）；三~五期合入 `49fba02f`、六~七期合入 `feffa24c`（均 2026-11-12）。
