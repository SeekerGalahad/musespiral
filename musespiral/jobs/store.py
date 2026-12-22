"""R4 任务存储 —— ~/.musespiral/jobs.jsonl（追加写 + 行级更新，字节级保留非候选行）。

Phase C 自 musespiral/core/jobs/ 提升为顶层 jobs/ 包（正典 §八 Phase C：从
core 提升为独立 infra 模块），行为零变更——相对导入层级 from ... import
config → from .. import config；行级原子写共用件改经同层
infra/storage/filesystem（正典 §2.3 infra/storage/，与 publish_log 共用）。

行结构（正典 §四-R4 契约）：
  {id: 短uuid, kind: adapt|pack|publish|batch_adapt|status,
   params: dict, status: queued|running|done|failed, phase: 进度标记（可选）,
   created/started/finished: ISO 秒级时间戳, error: 脱敏文本, result: 任意 JSON}

写路径纪律（复用 F17 analytics.sync_reads 的字节级经验）：
  - 建行走 append（O(1)，不重写全文件）；
  - 行级更新按字节读入 → 只改目标行 → 临时文件 + os.replace 原子重写；
    非候选行（非 UTF-8 字节行、损坏 JSON 行、CRLF 行尾）按原始字节整行
    保留，绝不经 errors="replace" 的 U+FFFD 不可逆替换；
  - 全部操作走模块级 threading.Lock（单写者串行，正典 §八 并发缓解）；
  - 路径每次现读 config.home_dir()——MUSESPIRAL_HOME 测试隔离即时生效。

kind 含 "status"：R3 状态动作契约上是合法 kind，但 Studio 侧按正典 §三-3
保持同步执行（瞬时动作不经任务层）；该值留给未来异步化时复用。
"""
from __future__ import annotations

import json
import os
import re
import uuid
from typing import Any

from ..infra.storage.filesystem import atomic_write_bytes as _atomic_write, line_tail as _line_tail
from .sqlite_store import (
    JOBS_DB_FILE,
    JOBS_FILE,
    SqliteJobStore,
    _LOCK,
    jobs_db_path,
    jobs_path,
    now_iso,
    parse_jsonl_line,
)

# 合法任务类型 / 任务状态（写入侧校验；读取侧容忍历史行）
# sync_stats：第十四期 F39 Studio 回采入口（stats --sync 既有链路进 job 层）
# compose_generate：第十八期 F48 创作台按反馈再生成（流式落 rounds/N.md）
# ingest：第二十期 F54 采集任务（源刷新→materials，services/ingest_service）
# clip：B 采集扩展 §1.3（F66/F67 剪藏与手动爬取的网络长动作进 job 保 UI 响应）
# visual_export：Phase C 视觉创作（F71/F72/F73 导出 PNG——B 路浏览器光栅秒级；
#   无浏览器降 C 路属 result.route 注记非 error）
# agent_run：Phase D F75（多步编排长动作——run 目录存证、jobs result 只放计数
#   无正文，设计 §1.1/§四-Q2）
# topic_radar：Phase D F78（三源选题聚合 + 可选 AI 增强；快照写 latest.json）
# pipeline：E1 金路径（2026-11-17 组合批）——check→title→cover→adapt→pack
#   混合管线（LLM 步=title+adapt：title 未配置走启发式；adapt 未配置时
#   xhs/zhihu 启发式降级、channels/douyin 硬失败可读引导，check/cover/pack
#   确定性——2026-11-18 勘正，原「其余确定性」与 generator 实现不符）；
#   串行调既有 service 函数，
#   每步 {step,status,detail,artifacts} 入 result.steps、失败即停（§3.7）
# book_search / book_fetch：R3 书源接驳（2026-11-18，架构设计 §四 R3 行）
#   ——book_search=引擎代理聚合搜索（长任务，submit 前探活缺席零 job）；
#   book_fetch=选章取文入素材库+R3.5 提炼管线（AI 失败章降级原文入库，
#   部分成功是合法终态——result 明列 M 完成/N 失败；正文不进 result，
#   原文在 ~/.musespiral/book_cache/ 章节缓存）
# tts_generate：G-T5 TTS 朗读（2026-11-19，调研吸收 §六）——正稿→朗读脚本
#   →edge-tts（微软免费端点，零 API key）合成 MP3 落文章目录；网络长动作
#   进 job 保 UI 响应，result={output,voice,rate,bytes,chars}
# plugin_pipeline：插件流水线（插件系统设计 §5.3，PL-2，18→19）——整条
#   用户可编排流水线只占 1 个 kind（内部节点不是独立 job，节点生命周期
#   归流水线管理）；steps 步级记账 {step,status,detail,artifacts}、失败
#   即停、正文在 ~/.musespiral/pipeline_runs/<run_id>/（result 计数无正文）
# quality_loop：P1-A 质量循环（2026-11-23，契约 §3.26）——check→AI 修复
#   →再 check 多轮长动作（每轮一次 chat_policed(task=rewrite)）；修复稿
#   <stem>.quality_fix.md 预览（原文零触碰）；result={rounds,fixes_applied,
#   final_result,output?}（19→20）
# localbook_fetch：B1 本地书籍选章素材化（2026-11-26，契约 §3.27）——逐章
#   现读现切（引用型，正文不落库）→ 每章一条 text 素材（payload 只放摘录，
#   全文留在用户磁盘）；幂等同章 skip；result={chapters_total,added_n,
#   skipped_n,skipped,failed,materials} 计数无正文（20→21）
# book_import：Tier C C0 书稿导入（2026-12-04，契约 §3.29，正典=TierC-01 §2.7）
#   ——文章/TXT/创作工坊会话 → 书稿；临时目录装配整体 rename（失败不留
#   半本书），协作式可取消（丢弃式：已装配内容随临时目录清理）；result=
#   {slug,chapters,structure,total_chars}（24→25）
# book_compile：Tier C C1 成书编译（2026-12-04，契约 §3.29，正典=TierC-01 §三）
#   ——预检（error 即 failed 带可读清单）→ 管线 → EPUB/TXT/DOCX/PDF 写出 →
#   compile/<profile>/ 落盘 + manifest；result={slug,profile,format,output,bytes,
#   units,warnings[],fallback?,hint?}（25→26）
# fiction_beats：Tier C C3 AI 起节拍（2026-12-04，契约 §3.29.2，正典=TierC-01
#   §4.2）——章节蓝图 + 卷提要 + 上一章 handoff + POV 过滤上下文 → 节拍表
#   YAML（chat_policed cache=False，解析/校验失败降温重试一次）；产物只写
#   beats/<node_id>.yaml（已有表时进 state/candidates/），正文零触碰；
#   result={slug,node_id,file,candidate,beats,brief,body_sha256}（26→27）
# fiction_expand：Tier C C3 按拍扩写（2026-12-04，契约 §3.29.2，正典=TierC-01
#   §4.3）——选中 1–N 拍逐拍一次调用，候选稿落 state/candidates/（不直写
#   正文）+ 确定性后检徽章 + fiction.candidate_ready；sum(target_chars) 超书级
#   字数闸在提交期拒绝（零 LLM 零 job）；取消=丢弃式（调用不中断、费用如实
#   入账）；result={slug,node_id,landed[],skipped[],limit,requested_chars,
#   cancelled?,note?}（27→28）
# fiction_extract：Tier C C4 章后状态抽取（2026-12-04，契约 §3.30，正典=TierC-02
#   §三）——已锁定章正文 → chat_policed(task=fiction_extract, cache=False) →
#   确定性校验（quote 逐字锚定 / 未出场实体丢弃）→ 提案落 state/patches/
#   （模型侧零写入通道，采纳是唯一真值路径）；严格模式 3 采样取 ≥2 一致；
#   由 finalize 第④步入队（lifecycle 只引用 kind 字符串）；同书同时只允许
#   一个（409）；result={slug,node_id,patch_file,proposals,samples,summary,
#   body_sha256}（28→29）
# fiction_pov_audit：Tier C C4 POV 审计 LLM 二遍（2026-12-04，契约 §3.30，
#   正典=TierC-02 §5.2）——只审 A5 确认/A6/B4/C2/D，第一遍确定性结果内联进
#   提示词；输出带行号与原句锚，锚不上即丢；审计只产批注不改稿（计费，
#   POST confirm 强制）；result={slug,node_id,annotations,dropped_unanchored,
#   first_pass}（29→30）
# fiction_deconstruct：拆书实验室（2026-12-06，契约 §3.32，正典=《musespiral-
#   拆书实验室-功能与后端设计-2026-12-06》§5.1）——外部书（书源/本地 TXT）
#   逐章确定性特征（零 LLM）+ 每章一次 chat_policed(task=chapter_digest,
#   cache=True) 抽结构 → `<root>/_deconstruct/<run_id>/chapters/<idx>.json`
#   （**不属于任何书目录**，零污染）；单章失败不阻塞其余章；预算超限整单
#   failed 且 notes 写明已用次数、不产出部分模板；result={run_id,status,
#   chapters,counts,calls,cache_hits,summary,run_dir,templates_written[]}（35→36）
# book_export_txt：跨菜单工作流打通（2026-12-07）——网络书逐章拉取（复用 book_cache）
#   → 合并标准 UTF-8 TXT 落 `~/.musespiral/localbooks/exported/` → 可选自动注册
#   本地书架；result={book_hash,filename,localbook_id,chapters_total,chapters_ok,
#   failed[],bytes,download_url}（36→37）
# voice_distill：Wave D-1 M1（2026-12-10）文风蒸馏任务。样本不足的请求不入队（37→38）
# backup_run：Wave D-1 M2（2026-12-10）Git 文本灾备。冲突的请求不入队（38→39）
# material_enrich：拆书与素材架构补强 P1-2（2026-12-11）素材空闲预加工批次。
#   候选只落 enrich/<id>.json sidecar，绝不写 materials.jsonl（39→40）
# fiction_story_bible：SB-M0 百万级长篇逆向设定集（2026-12-12，正典=《musespiral-百万级
#   长篇逆向设定集详细设计-2026-12-12》§5.1）——留 _ai_pool 的四阶段深度拆书作业，不阻塞
#   本地书/流水线快任务（40→41）
KINDS: frozenset[str] = frozenset({"adapt", "pack", "publish", "batch_adapt", "status", "annotate_rewrite", "fetch", "sync_stats", "compose_generate", "ingest", "clip", "visual_export", "agent_run", "topic_radar", "pipeline", "book_search", "book_fetch", "book_export_txt", "tts_generate", "podcast_render", "plugin_pipeline", "quality_loop", "localbook_fetch", "editorial_review", "xhs_deck_render", "video_render", "book_import", "book_compile", "fiction_beats", "fiction_expand", "fiction_extract", "fiction_pov_audit", "fiction_storyboard", "fiction_keyframe", "fiction_speaker", "fiction_audiobook", "fiction_animatic", "fiction_deconstruct", "voice_distill", "backup_run", "material_enrich", "fiction_story_bible"})
# 终态集合：done / failed 之外，Tier C C5 增 rate_limited（有声书遇 edge-tts
# 限流置暂停而非失败，由 runner.JobPaused 落盘——TierC-03 §4.3）。clean()
# 只删 done/failed（rate_limited 行保留待用户点「继续」）。
STATUSES: frozenset[str] = frozenset({"queued", "running", "done", "failed", "rate_limited"})

# 秘密值打码（与 studio.security._SECRET_RE 同源规则；core 层不依赖 studio，
# 正则保持两处同步——改动须双侧对拍）
_SECRET_RE = re.compile(r"(?i)\b(access_token|appid|secret|api_key|token)=([^&\s'\"),]+)")
_MAX_ERROR_CHARS = 200


def sanitize_error(text: str) -> str:
    """错误文本脱敏：敏感值打码 + 截断（路径打码按 root 由调用方层完成，core 无 root）。"""
    text = (text or "").strip()
    text = _SECRET_RE.sub(r"\1=***", text)
    if len(text) > _MAX_ERROR_CHARS:
        text = text[:_MAX_ERROR_CHARS] + "…"
    return text


def backend_name() -> str:
    """当前任务存储后端名（sqlite 默认；MUSESPIRAL_JOBS_BACKEND=jsonl 回退）。"""
    raw = (os.environ.get("MUSESPIRAL_JOBS_BACKEND") or "").strip().lower()
    return "jsonl" if raw == "jsonl" else "sqlite"


class JsonlJobStore:
    """旧版 jobs.jsonl 读写实现（字节级保留非候选行；可通过 MUSESPIRAL_JOBS_BACKEND=jsonl 回退）。"""

    @staticmethod
    def _parse(raw: bytes) -> dict[str, Any] | None:
        """单行解析；非 UTF-8 / 损坏 JSON / 非对象 → None（容忍，不抛错）。"""
        return parse_jsonl_line(raw)

    # ---- 写 ----

    def create(self, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        """追加一条 queued 行，返回新 job（id 为 8 位短 uuid，避让既有 id）。"""
        if kind not in KINDS:
            raise ValueError(f"未知任务类型: {kind}（可选: {'/'.join(sorted(KINDS))}）")
        with _LOCK:
            path = jobs_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            existing: set[str] = set()
            if path.exists():
                for line in path.read_bytes().splitlines():
                    obj = self._parse(line)
                    if obj is not None and isinstance(obj.get("id"), str):
                        existing.add(obj["id"])
            job_id = uuid.uuid4().hex[:8]
            while job_id in existing:
                job_id = uuid.uuid4().hex[:8]
            job: dict[str, Any] = {
                "id": job_id,
                "kind": kind,
                "params": params,
                "status": "queued",
                "created": now_iso(),
            }
            with path.open("ab") as f:
                f.write(json.dumps(job, ensure_ascii=False, default=str).encode("utf-8") + b"\n")
            return job

    def update(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        """行级合并更新（status/phase/started/finished/error/result…）。

        按字节读入全文件，仅重写 id 命中的行（保留该行原行尾字节），其余行
        （含损坏行/非 UTF-8 行）原样字节保留后原子重写；id 不存在返回 None。
        """
        with _LOCK:
            path = jobs_path()
            if not path.exists():
                return None
            lines = path.read_bytes().splitlines(keepends=True)
            updated: dict[str, Any] | None = None
            for i, line in enumerate(lines):
                obj = self._parse(line)
                if obj is None or obj.get("id") != job_id:
                    continue
                updated = {**obj, **fields}
                lines[i] = json.dumps(updated, ensure_ascii=False, default=str).encode(
                    "utf-8"
                ) + _line_tail(line)
                _atomic_write(path, b"".join(lines))
                break
            return updated

    def clean(self) -> int:
        """删除 done/failed 行（字节级保留其余行），返回删除行数。"""
        with _LOCK:
            path = jobs_path()
            if not path.exists():
                return 0
            kept: list[bytes] = []
            removed = 0
            for line in path.read_bytes().splitlines(keepends=True):
                obj = self._parse(line)
                if obj is not None and obj.get("status") in ("done", "failed"):
                    removed += 1
                else:
                    kept.append(line)
            if removed:
                _atomic_write(path, b"".join(kept))
            return removed

    # ---- 读 ----

    def get(self, job_id: str) -> dict[str, Any] | None:
        """按 id 取单条（自尾向头找——新 job 在文件尾）；不存在返回 None。"""
        with _LOCK:
            path = jobs_path()
            if not path.exists():
                return None
            for line in reversed(path.read_bytes().splitlines()):
                obj = self._parse(line)
                if obj is not None and obj.get("id") == job_id:
                    return obj
            return None

    def list(self, limit: int | None = 50) -> list[dict[str, Any]]:
        """任务列表（新在前；None=全部）。损坏行跳过不计入。"""
        with _LOCK:
            path = jobs_path()
            if not path.exists():
                return []
            out: list[dict[str, Any]] = []
            for line in reversed(path.read_bytes().splitlines()):
                obj = self._parse(line)
                if obj is None:
                    continue
                out.append(obj)
                if limit is not None and len(out) >= limit:
                    break
            return out


class JobStore:
    """任务存储门面：默认 SQLite WAL（自动迁移旧 jobs.jsonl），支持 MUSESPIRAL_JOBS_BACKEND=jsonl 回退。"""

    _sqlite = SqliteJobStore()
    _jsonl = JsonlJobStore()

    @staticmethod
    def _parse(raw: bytes) -> dict[str, Any] | None:
        return parse_jsonl_line(raw)

    def _impl(self) -> SqliteJobStore | JsonlJobStore:
        return self._jsonl if backend_name() == "jsonl" else self._sqlite

    def create(self, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        impl = self._impl()
        if isinstance(impl, SqliteJobStore):
            return impl.create(kind, params, allowed_kinds=KINDS)
        return impl.create(kind, params)

    def update(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        return self._impl().update(job_id, **fields)

    def clean(self) -> int:
        return self._impl().clean()

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self._impl().get(job_id)

    def list(self, limit: int | None = 50) -> list[dict[str, Any]]:
        return self._impl().list(limit=limit)
