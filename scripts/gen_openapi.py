#!/usr/bin/env python3
"""OpenAPI 3.1 规格导出（2026-11-24 W5-F4）。

从**路由自省清单**（scripts/route_manifest.py 同一事实源）+ 契约锁生成规格：
不手写、不解析 handler 内部（参数只描述已知必填项）。目的=让「128 端点、
参数名两套」这件事变成可查的机器可读规格（本轮实测三次猜错参数的根因）。

用法：
    python3 scripts/gen_openapi.py            # 打印 JSON 到 stdout
    python3 scripts/gen_openapi.py --apply    # 写入 docs/openapi.json
"""
from __future__ import annotations

import json
import pathlib

def _project_version() -> str:
    """版本单一事实源=pyproject.toml（避免硬编码漂移，0.5.3 起）。"""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    return re.search(r'^version\s*=\s*"([^"]+)"', (root / "pyproject.toml").read_text(), re.M).group(1)

import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from scripts.route_manifest import _action_routes, _get_routes  # noqa: E402

MS = pathlib.Path(__file__).resolve().parent.parent
OUT = MS / "docs" / "openapi.json"

# 已知必填查询/请求参数（人工维护的最小集：只列被实测验证过的必填项；
# 其余标为 optional/unknown —— 规格的价值在于「可查」，不在于穷尽）
GET_PARAMS = {
    "/api/article": ["path"],
    "/api/article/body": ["path"],
    "/api/article/html": ["path"],
    "/api/article/pack": ["path"],
    "/api/article/review": ["path", "note"],
    "/api/article/diff": ["path"],
    "/api/annotations": ["path"],
    "/api/materials/detail": ["id"],
    "/api/materials/file": ["id"],
    "/api/materials/iterations": ["id"],
    "/api/materials/iterations/diff": ["id"],
    "/api/materials/search": ["q"],
    "/api/booksource/one": ["url"],
    "/api/compose/session": ["slug"],
    "/api/book/info": ["sourceUrl", "bookUrl"],
    "/api/book/toc": ["sourceUrl", "bookUrl"],
    "/api/book/original": ["path"],
    "/api/media/preview": ["path"],
    "/api/tts/file": ["path"],
    "/api/visual/design": ["path"],
    # Wave B-3 B3-S1（2026-12-08，正典=WaveB3 详细设计 §3.4.1/§3.4.2）：轻量物料包
    # 导出流——article 必填（root 内相对路径，三道门）；include_mp4 为可选
    # 0|1 开关（非字符串必有语义，不入必填表，形状见 handler docstring）。
    "/api/video/export": ["article"],
    # Studio 2.0 Phase 1（2026-12-10，正典=Studio2.0 Phase1 详细设计 §2.2）：
    # 运行前透明预检——id 必填（已存流水线或官方配方 id，_PIPE_ID_RE）；mids
    # 为可选逗号分隔素材 id（≤50；空/缺省=只做节点链与算力判定），不入必填表。
    # 配方墙 /api/pipelines/recipes 无参，不登记。
    "/api/pipelines/preflight": ["id"],
    # Wave D-1 M1（2026-12-10）：原创度台账——target_type=article|book 与 target 均必填
    "/api/provenance/report": ["target_type", "target"],
    # 拆书与素材架构补强 P1-2（2026-12-11）：候选批量读——ids 逗号分隔可选
    # （缺省空集回空 items，上限 100 个），不入必填表。
    "/api/materials/enrich": [],
    # SB-M3（2026-12-12，契约 §3.33，正典=《musespiral-百万级长篇逆向设定集详细设计
    # -2026-12-12》§4.2）：设定集读面——book_hash 必填（16 位 hex 书目指纹）；
    # section/item_id/sub_type/lens 可选，见表 GET_OPTIONAL_PARAMS。
    "/api/deconstruct/bible": ["book_hash"],
}
# 动作请求体必填参数（规范名优先；alias 列在描述里）
ACTION_PARAMS = {
    "/api/action/cover": {"required": ["path"], "aliases": {"article": "path"}},
    "/api/action/adapt": {"required": ["path", "platform"], "aliases": {"article": "path"}},
    "/api/action/pack": {"required": ["path", "platform"], "aliases": {"article": "path"}},
    "/api/action/refine": {"required": ["id", "action"], "aliases": {}},
    "/api/action/quality_loop": {"required": ["path"], "aliases": {"article": "path"}},
    "/api/action/title_ab": {"required": ["path", "mode"], "aliases": {"article": "path"}},
    "/api/compose/new": {"required": ["slug"], "aliases": {}},
    "/api/compose/add": {"required": ["slug", "path|material_id|article_slug(恰一)"], "aliases": {}},
    "/api/compose/decide": {"required": ["slug", "round", "block", "action"], "aliases": {}},
    "/api/compose/generate": {"required": ["slug"], "aliases": {}},
    "/api/compose/adopt": {"required": ["slug"], "aliases": {}},
    "/api/booksource/import": {"required": ["text_or_url"], "aliases": {}},
    "/api/booksource/import_apply": {"required": ["text_or_url"], "aliases": {}},
    "/api/book/search": {"required": ["key"], "aliases": {}},
    "/api/sources/verify": {"required": ["id"], "aliases": {}},
    "/api/sources/enabled": {"required": ["id", "enabled"], "aliases": {}},
    "/api/materials/triage": {"required": ["id"], "aliases": {}},
    "/api/materials/collections": {"required": ["action"], "aliases": {}},
    "/api/action/bookengine_demo": {"required": [], "aliases": {}},
    "/api/pipelines": {"required": ["id"], "aliases": {}},
    # Wave B-2 B2-S1（2026-12-08，正典=WaveB2 详细设计 §3.4.2）：只登记
    # 字符串型的已核验必填项——slop-check 必填 content（当前编辑器正文，
    # 上限 200,000 字）；bind-sources 必填 article（material_ids 为字符串
    # 数组，非本表只产 string schema 的登记形态，形状见函数 docstring）。
    "/api/article/slop-check": {"required": ["content"], "aliases": {}},
    # SB-M3（2026-12-12，契约 §3.33）：resolve 的 yaml 与 resume 互为二选一（不可 express 为
    # 单字段必填），故只登记 book_hash；adopt 只登记 book_hash（items 可选=全采）。
    "/api/deconstruct/bible/resolve": {"required": ["book_hash"], "aliases": {}},
    "/api/deconstruct/bible/adopt": {"required": ["book_hash"], "aliases": {}},
    "/api/deconstruct/bible/import-book": {"required": ["book_hash", "slug"], "aliases": {}},
    "/api/article/bind-sources": {"required": ["article"], "aliases": {}},
}

# 可选查询参数（只列有真实语义者；形状同 GET_PARAMS 的 string/integer 两型）。
GET_OPTIONAL_PARAMS: dict[str, list[tuple[str, str]]] = {
    # Wave D-1 M1（2026-12-10）：文风读面可按人设取
    "/api/voice": [("persona", "string")],
    # Wave D-1 M2（2026-12-10）：归因窗口 7–365
    "/api/insight/attribution": [("days", "integer")],
    # P1-2（2026-12-11）：预加工候选批量读——ids 逗号分隔（上限 100）
    "/api/materials/enrich": [("ids", "string")],
    # SB-M3（2026-12-12）：设定集读面选段与单卡/预检定位（缺省 overview）
    "/api/deconstruct/bible": [("section", "string"), ("sub_type", "string"),
                               ("item_id", "string"), ("lens", "string"),
                               ("slug", "string"), ("mode", "string"), ("items", "string")],
}

# 200 响应描述覆盖（默认「OK（JSON 或字节流）」；此处是已核验的业务语义）。
GET_RESPONSE_DESC: dict[str, str] = {
    "/api/voice": "当前文风、提案摘要与样本预览",
    "/api/provenance/report": "原创度与引文血统",
    "/api/insight/attribution": "发布归因矩阵；样本不足时 sufficient:false",
    "/api/backup/status": "Git 灾备状态与最近 tar 备份",
    "/api/materials/enrich": "预加工候选 sidecar 批量读（{id: 候选}，纯读）",
    "/api/deconstruct/bible": "设定集读面：section=list|overview|resolution|card|matrix|adopt_diff|book_preview（纯读零 LLM）",
}

# POST 额外响应（如冲突 409）与非默认 200 语义。
POST_EXTRA_RESPONSES: dict[str, dict] = {
    "/api/backup/run": {
        "200": "job_id",
        "409": "已有灾备在运行",
    },
}
POST_SUMMARY_SUFFIX: dict[str, str] = {
    "/api/voice/save": "",
}
# 摘要逐字覆盖（Wave D-1 M1/M2 手工入册时用「括号内分号」形态，与别名族
# 的「括号外分号」不同；逐字节保留，勿在重生成时顺手统一）。
POST_SUMMARY_OVERRIDE: dict[str, str] = {
    "/api/voice/distill": "POST /api/voice/distill（动作接口，必须带 confirm:true；样本不足不建任务）",
    "/api/insight/attribution_brief": "POST /api/insight/attribution_brief（动作接口，必须带 confirm:true；样本不足不调用模型）",
    "/api/backup/run": "POST /api/backup/run（动作接口，必须带 confirm:true；冲突 409）",
}
POST_RESPONSE_DESC: dict[str, str] = {
    "/api/voice/distill": "job_id，或 sufficient:false",
    "/api/voice/save": "已保存或 ok:false",
    "/api/insight/attribution_brief": "建议列表，或 ok:false",
    "/api/materials/compact": "压缩结果（compacted / reason / 行数 / 备份名）",
    "/api/materials/enrich": "job_id（预加工批次）",
    "/api/deconstruct/bible/resolve": "已保存（saved.backup）与/或续跑 job_id",
    "/api/deconstruct/bible/adopt": "adopted / collection_id / material_ids",
    "/api/deconstruct/bible/import-book": "codex / hooks 导入统计与 jump_hash",
}

# 只声明 required、不展开 properties 的 POST（Wave D-1 M1/M2 手工入册时的形态；
# 逐字节保留，避免重生成顺手改写他轨已核验的条目）。
POST_MINIMAL_BODY: frozenset[str] = frozenset({
    "/api/voice/distill",
    "/api/voice/save",
    "/api/insight/attribution_brief",
    "/api/backup/run",
})


def _op(path: str, method: str) -> dict:
    if method == "get":
        params = GET_PARAMS.get(path)
        op: dict = {
            "summary": f"GET {path}",
            "responses": {
                "200": {"description": GET_RESPONSE_DESC.get(path, "OK（JSON 或字节流）")}
            },
        }
        entries = [
            {"name": p, "in": "query", "required": True, "schema": {"type": "string"}}
            for p in (params or [])
        ]
        entries += [
            # 可选参数只登记已核验者（波形见 GET_OPTIONAL_PARAMS）
            {"name": n, "in": "query", "required": False, "schema": {"type": t}}
            for n, t in GET_OPTIONAL_PARAMS.get(path, [])
        ]
        if entries:
            op["parameters"] = entries
        return op
    spec = ACTION_PARAMS.get(path, {"required": [], "aliases": {}})
    required = spec.get("required", [])
    aliases = spec.get("aliases", {})
    if path in POST_SUMMARY_OVERRIDE:
        desc = POST_SUMMARY_OVERRIDE[path]
    else:
        # 别名族形态（既有快照逐字）：`POST <path>（动作接口，必须带 confirm:true
        # ）；参数别名：…`——别名段在括号外。
        desc = f"POST {path}（动作接口，必须带 confirm:true）"
        if aliases:
            desc += "；参数别名：" + "、".join(f"{k}→{v}" for k, v in aliases.items())
        desc += POST_SUMMARY_SUFFIX.get(path, "")
    schema: dict = {
        "type": "object",
        "required": ["confirm"] + [r for r in required if "|" not in r],
    }
    if path not in POST_MINIMAL_BODY:
        schema["properties"] = {
            "confirm": {"type": "boolean", "description": "人审闸门，必须 true"},
            **{r: {"type": "string"} for r in required},
            **{a: {"type": "string", "description": f"别名，等价 {v}"} for a, v in aliases.items()},
        }
    body: dict = {
        "required": True,
        "content": {"application/json": {"schema": schema}},
    }
    extra = POST_EXTRA_RESPONSES.get(path, {})
    responses: dict = {}
    if extra:
        responses.update({code: {"description": text} for code, text in extra.items()})
    else:
        responses["200"] = {
            "description": POST_RESPONSE_DESC.get(
                path, "OK（{ok:true} 或 {ok:false} 业务层语义）"
            )
        }
    return {"summary": desc, "requestBody": body, "responses": responses}


def build() -> dict:
    gets = _get_routes()
    acts = _action_routes()
    paths: dict = {}
    for p in gets:
        paths.setdefault(p, {})["get"] = _op(p, "get")
    for p in acts:
        paths.setdefault(p, {})["post"] = _op(p, "post")
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "musespiral Studio local API",
            "version": _project_version(),
            "description": "本地回环 API（127.0.0.1:8766）。全部 POST 动作需 confirm:true。"
                           "本规格由 scripts/gen_openapi.py 从路由自省清单生成。",
        },
        "servers": [{"url": "http://127.0.0.1:8766"}],
        "paths": dict(sorted(paths.items())),
    }


def main() -> int:
    spec = build()
    text = json.dumps(spec, ensure_ascii=False, indent=1)
    if "--apply" in sys.argv:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text + "\n", encoding="utf-8")
        n_get = sum(1 for v in spec["paths"].values() if "get" in v)
        n_post = sum(1 for v in spec["paths"].values() if "post" in v)
        print(f"已写入 {OUT}：{len(spec['paths'])} 路径（GET {n_get} / POST {n_post}）")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
