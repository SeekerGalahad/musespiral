# musespiral

> **开源的内容流水线**：素材进来，成稿出去，每个 AI 判断你都能改。

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-4146%20passed-success.svg)](tests/)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

**视频 / 音频 / 字幕 / 文档 / 网页 / 书籍 → 转写切片 → 结构化成稿 → 多平台发布 → 反哺回素材库**

![demo](https://raw.githubusercontent.com/SeekerGalahad/musespiral/main/docs/demo.gif)

> 25 秒看完：素材库 → 创作工坊的逐块裁决 → 文章里的时间戳锚 → 洞察里的写作节奏。

---

## 它解决什么问题

你有一个 8.5 小时的讲座视频，想把它变成一篇能发布的图文稿。

**传统做法**：看视频 → 手记 → 写稿 → 找图 → 排版 → 发布。耗时以天计。

**用 SaaS 工具**：上传 → AI 吐一篇稿 → 但你不能改它的判断（哪些是重点？怎么组织？），也不方便接回你的素材库。

**musespiral**：跑一条流水线，**每个 AI 判断都是建议，你决定采纳哪些**。

```bash
# 1. 找本地媒体
musespiral plugins list                          # 看 9 个内置插件
musespiral plrun run \
  --node "local-file:{path: /path/to/lecture.mp4}" \
  --node transcribe \
  --node key-segment \
  --node frame-grab \
  --node article-writer \
  --node material-sink

# 2. 产物：带时间戳锚的图文稿，每个 AI 判断都是 draft 态
#    - 切片：AI 建议 8 段 [全部采纳] [逐条审查]
#    - 成稿：AI 建议稿 [采纳] [重新生成] [对比两版]

# 3. 有字幕就跳过 ASR（快 100 倍，准确率 100%）
musespiral plrun run \
  --node "subtitle:{subtitle_path: lecture.srt, media_path: lecture.mp4}" \
  --node key-segment --node frame-grab --node article-writer --node material-sink
```

---

## 三个核心差异

### ① 时间戳锚：文章可回溯到视频原处

```markdown
## 多头注意力的并行扩展

[00:03:35](#t=215) 上一页我们学会了单个注意力怎么算，可只从一个角度看句子
难免片面，所以这一页把它升级成多头。

![](images/frame_03_214.9s.jpg)
*图：00:03:35 处关键帧（来源片段 00:03:35–00:03:37）*
```

**这是「视频转文章」相对于「看视频」的唯一增量**——不是把视频变成字，是让文字可回溯。

现有竞品（markitdown / docling / gpt-researcher / storm）**都没有这个能力**。

### ② AI 产物默认是「建议」不是「结论」

```
AI 产出 → [draft 建议] → 人工裁决 → [adopted 正式]
              ↓                        ↓
         [discarded 弃用]         可用可发布
```

- 每条 AI 判断（切片 / 成稿 / 摘要）带 `draft` 状态 + 琥珀徽章
- 可**采纳** / **重新生成**（保留旧版供对比）/ **弃用**
- 一次提炼不满意？带 feedback 重生成 → 进版本链 → 两版 diff → 回退也进链

**默认保守，但允许切全自动**（`auto_adopt: true`）——信任 AI 的用户不被强制审查。

### ③ 飞轮闭环：发布出去的内容能回流

```
外部源 → 素材池 → 创作 → 发布
   ↑                       ↓
   └──── 反哺 ←────────────┘
```

- 已发布文章可反哺回素材库（全文归档 / 段落摘取 / AI 提炼论点）
- `⌘⇧I` 灵感速记：任意视图按一下，一句话进素材库
- 素材有血统链（`provenance.chain`）+ 打磨版本链（v1/v2/v3 + diff + 回退）

---

## 架构总览

```mermaid
flowchart TB
    subgraph IN["① 输入层"]
        direction LR
        I1["视频 / 音频"]
        I2["字幕 SRT/VTT"]
        I3["文档 PDF/DOCX/EPUB"]
        I4["网页 / 书籍"]
    end
    subgraph PROC["② 处理层 · 插件流水线"]
        direction LR
        P0{{"编排：switch / loop<br/>相邻节点契约类型校验"}}
        P1["transcribe<br/>whisper"]
        P2["key-segment"]
        P3["frame-grab"]
        P4["article-writer"]
    end
    subgraph JUDGE["③ 裁决层 · AI 只是建议"]
        direction LR
        J1["draft<br/>琥珀徽章"]
        J2["adopt<br/>进版本链"]
        J3["regenerate<br/>保留旧版对比"]
    end
    subgraph OUT["④ 输出层"]
        direction LR
        O1["公众号"]
        O2["小红书"]
        O3["知乎 / Markdown"]
    end
    LIB[("素材库<br/>血统链 · 打磨版本链")]
    INS[("洞察<br/>写作节奏 · 发布数据")]

    I1 & I2 & I3 & I4 --> P0
    P0 --> P1 --> P2 --> P3 --> P4
    P4 --> J1
    J1 --> J2
    J1 -.->|不满意| J3
    J3 -.->|feedback 重生| J1
    J2 --> O1 & O2 & O3
    O1 & O2 & O3 -.->|发布数据回流| INS
    INS -.->|反哺素材 / 论点| LIB
    LIB --> P0
```

四个层各自独立可替换：换转写器只动 `transcribe`，换平台只动输出适配器；**裁决层是唯一的人工闸门**，AI 永远只产出 `draft`。

---

## 快速开始

```bash
git clone <repo> && cd musespiral
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[test]"

# 可选：音视频转写（约 85MB + 首次下模型 1.6GB）
pip install faster-whisper

# 可选：文档提取（PDF/DOCX，约 7MB）
pip install pdfplumber python-docx

pytest -q   # 4146 passed, 3 skipped
```

启动本地工作台（13 个视图，Studio 只绑 127.0.0.1，数据不出本机）：

```bash
musespiral studio --root tests/fixtures/studio_demo
# → http://127.0.0.1:8766
```

视图：发布中心 / 素材库 / 书籍 / 视觉编辑 / 创作工坊 / 书稿 / 洞察 / 源中枢 / 设置 / 文章详情 / 插件清单 / 流水线运行 / 阅读面板 / 提示词

---

## 插件系统

**契约优先于实现**：插件之间只通过 10 种类型化契约通信，不共享内存、不互相 import。

```json
{
  "id": "transcribe",
  "kind": "process",
  "inputs":  { "media_path": {"type": "file/path", "required": true} },
  "outputs": { "transcript": {"type": "segments"} },
  "runtime": { "type": "python", "entry": "plugin.py:run" },
  "permissions": ["fs:read"]
}
```

**这一条纪律让三件事同时成立**：
- **可替换**——faster-whisper → FunASR 只换一个插件，下游零改动
- **可静态校验**——保存流水线时检查相邻节点类型接不接得上
- **可跨语言**——`exec` runtime 支持任意可执行程序

### 批量操作

多篇一次处理（不发公众号——终发永远人工）：

```bash
# Studio：发布中心多选 → 工具条「批量检查」/「批量打包」
# API：POST /api/action/batch_check  {paths:[...], platform?}
#      POST /api/action/batch_pack   {paths:[...], platform}
```

批量检查逐篇返回 fail/warn/pass 与首条失败原因，**单篇出错不中断整批**；
批量打包逐篇生成物料目录。上限 200 篇/次。

### 内置 12 个插件

| 插件 | 类型 | 职责 |
|---|---|---|
| `local-file` | source | 校验本地媒体（9 种音视频格式） |
| `local-scan` | source | 扫描目录找音视频（roots 白名单 + 隐私目录硬排除 + 限额防卡死） |
| **`transcribe`** | process | 音视频转写（每段带 `avg_logprob` / `no_speech_prob` 质量信号） |
| **`subtitle`** | process | 字幕直出 segments（跳过 ASR，快 100 倍、准确率 100%） |
| **`doc-extract`** | process | PDF/DOCX/EPUB/MD/TXT → 文本（**纯标准库解析 EPUB，零 AGPL 依赖**） |
| `key-segment` | process | 识别关键段落（AI + 规则降级双路径） |
| `frame-grab` | process | 抽关键帧 / 裁剪片段（避开转场，窗口感知锚） |
| `article-writer` | process | 组织成带时间戳锚的图文稿（AI + 模板双路径） |
| `material-sink` | sink | 落库为素材（preview 态 + 血统链） |
| `duration-switch` | control | 按时长路由（>300s 走完整切片链，短视频直出成稿） |
| `refine-segments` | process | 循环体工人：逐段精炼口语转写为书面语（loop 语义实战） |
| `word-count` | sink | 字数/词数/行数统计（`exec` runtime 实战：bash + stdin/stdout JSON） |

**写自己的插件**：放一个目录到 `~/.musespiral/plugins/<id>/`，含 `manifest.json` + `plugin.py`。`manifest 即 UI`——插件详情页自动从清单渲染，不用写一行 HTML。

---

## 代码分层

上面的架构总览讲的是**数据怎么流**，这一节讲的是**代码怎么分层**——两者是同一件事的两个视角。

```
表示层    commands/ (CLI)  ·  studio/ (本地 Web 工作台)
   ↓
服务层    services/ (编排：compose / refine / pipeline / materials …)
   ↓
领域层    core/ (纯逻辑：plugins / materials / composition / version / tts …)
   ↓
基础设施  infra/ (AI 网关 / fetcher / media_gen / booksource …)
```

- **零外部依赖前端**：`ui.html` + `assets/core.js` + `assets/views/*.js`，零 CDN、零构建链、零 npm。视图按需懒加载（首屏 143KB / 预算 240KB）
- **分层用测试强制**：`core` 不得 import `infra`/`services`；`services`/`studio` 零直接网络（必经 `infra/fetcher`）

---

## 本地书籍（TXT）

**开源主推的能力：读你磁盘上的 `.txt`，把它变成可引用的素材。** 与「书籍检索」（抓第三方网络书源）性质不同——这里不抓任何站点，只解析你自己的文件。

### 一条红线：只读，不复制

导入一本书**不复制文件**。书架里只有两件元数据：`meta.json`（路径/编码/章节规则/统计）与 `chapters.json`（章节的字符偏移）。正文永远从你磁盘上的原文件现读现切——你改一个字节，阅读面板里的字立刻跟着变；你删掉文件，书架如实报「原文件已不可读」。

选章入素材库同理：素材里只放 **≤500 字摘录 + 章节定位**（`payload = {local_book_id, chapter_n, chars, excerpt}`），整章正文不进库。

```bash
# Studio：书籍 → 本地书架 → 填绝对路径 → 导入 TXT → 点书卡读 → 选章入素材库
# API
POST /api/localbook/add      {path, title?, author?, rule?, confirm}
GET  /api/localbook/list
GET  /api/localbook/info?id=
GET  /api/localbook/toc?id=
GET  /api/localbook/chapter?id=&n=
POST /api/localbook/reparse  {id, rule?, confirm}
POST /api/localbook/remove   {id, confirm}     # 只删书架条目，你的文件零触碰
POST /api/materials/from-local-chapters {id, chapters:[n…], confirm}
```

### 编码与章节：如实告诉你探测结果

- **编码探测零依赖**（不引 chardet）：BOM → UTF-8 严格试解 → GB18030 → Big5，带置信度。双字节两族互相可解（Big5 的字节串用 GB18030 也能「解得出」但全是乱码），所以还有一层可读性打分——解得出 ≠ 解得对。
- **章节规则是 JSON，不是代码**：内置三档 `cn-novel-standard`（第X章/节/回/卷）/ `cn-classic`（古典回目）/ `plain-split`（无结构定长切块）。新增规则 = 往 `~/.musespiral/localbook-rules/` 放一个 JSON；写错的 JSON 跳过并计数，不让一个坏规则拖垮整个书架。
- **认不出章节就说认不出**：正则命中 < 3 章 → 按 5000 字定长切块，书架卡片上写「未识别章节结构」，不拿「0 章」冒充空书。
- **阅读面板零重构复用**：本地书的目录与网络书同形（`{title, index, url}`，`url = localbook:<id>#<n>`），阅读面板按 `origin` 前缀分派数据面，DOM/交互/样式一字不改。

---

## 与竞品的关系

| 你需要的 | 用谁 |
|---|---|
| 只要文档转文本 | [markitdown](https://github.com/microsoft/markitdown)（★197K，格式最全） |
| 只要深度研究报告 | [gpt-researcher](https://github.com/assafelovic/gpt-researcher) / [storm](https://github.com/stanford-oval/storm) |
| 只要笔记管理 | [siyuan](https://github.com/siyuan-note/siyuan) / [joplin](https://github.com/laurent22/joplin) |
| **把素材跑成可发布的多平台内容，且能控制每个 AI 判断** | **musespiral** |

musespiral 不与它们竞争单项能力，而是**把「素材 → 成稿 → 发布 → 反哺」串成一条你能中途介入的流水线**。

---

## 设计原则

1. **AI 产物默认是建议**——`draft` 态可用但明确标记，用户决定是否采纳
2. **契约优先于实现**——插件间只通信类型化契约，可替换可校验
3. **本地优先**——核心零网络，数据不出本机，Studio 只绑 127.0.0.1
4. **诚实报错**——扫描版 PDF 明确拒绝而非返回空；缺依赖给可读指引而非 ImportError
5. **机器门优先于人工审查**——许可证、体积、分层、契约锁全部有测试兜底

---

## 状态

**Beta**。核心链路已跑通：

- **4146 个测试通过**、3 个跳过（本地样本与参考仓缺席，及一条由集成轮真链路覆盖的降级分支）
- 12 个插件、14 个前端视图（含 #book 书稿写作台）
- 真实素材验证：513 秒中文讲座 → 221 段转写 → 8 关键帧 → 带时间戳锚的图文稿 → 素材库
- 发布链路真机验证：Markdown → 审核 → 图片上传 → 公众号**草稿创建成功**

**未完成**：扫描版 PDF 的 OCR、公众号正式发表（freepublish 需认证主体，草稿之后目前人工后台完成）。

---

## 许可证

[MIT](LICENSE)。依赖全部宽松许可（MIT / Apache-2.0 / BSD / LGPL），**零 AGPL/GPL 污染**（有机器门守护：`tests/test_license_compliance.py`）。

---

## 贡献

见 [CONTRIBUTING.md](CONTRIBUTING.md)。两条硬规则：

1. **不要引入 AGPL/GPL 依赖**——机器门会拦住你
2. **加了 AI 能力就要加裁决**——AI 产物默认 `draft`，用户能采纳 / 重生成 / 弃用
