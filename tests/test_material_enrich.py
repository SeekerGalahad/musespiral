"""素材本地空闲预加工测试（P1-2，core/materials/enrich.py + enrich_service.py）。

正典=拆书与素材架构补强详细设计 §3.3 C1 + §7 必备。覆盖：sidecar 落盘与
materials.jsonl 逐字节不变（HITL 隔离红线）+ 二次执行缓存零 LLM；解析
（围栏/超长截断/标签规范化/缺摘要报错）；空文本跳过；路径穿越 id 拒绝；
单条坏响应隔离；协作式取消保留已完成；BudgetExceeded 立即终止；
批量读上限；L4 动作 confirm 闸门与参数校验（ROUTES 直接调用，不经注册表）。
MUSESPIRAL_HOME 指 tmp 隔离（conftest 钩子默认 off，chat_fn 全桩零出网）。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from musespiral.core.materials import enrich as enrich_core
from musespiral.core.materials import model
from musespiral.infra.ai.gateway import BudgetExceeded
from musespiral.infra.ai.profiles import AIError
from musespiral.services import materials_service as svc
from musespiral.services.materials import enrich_service as esvc
from musespiral.studio import enrich_actions
from musespiral.studio.security import _HttpError, _StudioContext


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


def _material(uri: str, text: str = "正文内容足够长的一段素材文本，这里继续补充到二十字以上。") -> dict:
    return model.make_material(
        mtype="text", source_id="kb", uri=uri, title=uri,
        payload={"text": text}, fetched_at="2026-12-10T10:00:00",
    )


def _ok_chat(calls: list) -> object:
    def _chat(messages, **_kw):  # noqa: ANN001 - 桩签名同 gateway caller
        calls.append(messages)
        return json.dumps({
            "ai_summary": "一段摘要。",
            "suggested_tags": ["训练", "!!!", "训练", "x" * 30],
            "key_points": ["要点一", "  ", "要点二"],
        }, ensure_ascii=False)
    return _chat


def _digest(env: Path) -> str:
    p = env / "materials" / "materials.jsonl"
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else ""


# ── core 纯函数 ────────────────────────────────────────────────────────


def test_build_enrich_input_priority_and_skip() -> None:
    m = _material("a.md", text="正文" * 30)
    assert "正文" in enrich_core.build_enrich_input(m)
    link = model.make_material(mtype="link", source_id="kb", uri="a-link", title="t",
                               payload={"url": "https://example.com"}, fetched_at="2026-12-10T10:00:00")
    assert enrich_core.build_enrich_input(link) == ""
    ocr = model.make_material(mtype="image", source_id="kb", uri="a-img", title="t",
                              payload={"meta": {"ocr_text": "识别文本" * 10}}, fetched_at="2026-12-10T10:00:00")
    assert "识别文本" in enrich_core.build_enrich_input(ocr)


def test_normalize_enrich_output_truncates_and_normalizes() -> None:
    """L2 纯归一化：已解析对象 → 截断/标签规范化/去重；缺摘要与非对象抛 ValueError。"""
    out = enrich_core.normalize_enrich_output({
        "ai_summary": "摘" * 200,
        "suggested_tags": ["训练", "!!!", "x" * 30, "ok"],
        "key_points": ["太长" + "字" * 100, ""],
    })
    assert len(out["ai_summary"]) == 120
    assert out["suggested_tags"] == ["训练", "ok"]
    assert out["key_points"] == ["太长" + "字" * 78]
    with pytest.raises(ValueError):
        enrich_core.normalize_enrich_output({"suggested_tags": []})
    with pytest.raises(ValueError):
        enrich_core.normalize_enrich_output(["不是", "对象"])


def test_parse_enrich_output_extracts_fenced_json() -> None:
    """L3 解析：围栏/散文包裹抽取 → 归一化；无对象抛 ValueError（core 无 json 后解析归 service）。"""
    payload = json.dumps({"ai_summary": "摘要。", "suggested_tags": ["训练"], "key_points": ["要点"]},
                         ensure_ascii=False)
    out = esvc.parse_enrich_output(f"```json\n{payload}\n```")
    assert out == {"ai_summary": "摘要。", "suggested_tags": ["训练"], "key_points": ["要点"]}
    assert esvc.parse_enrich_output(f"前置说明 ```\n{payload}\n``` 后置说明")["ai_summary"] == "摘要。"
    long_payload = json.dumps({"ai_summary": "摘" * 200, "suggested_tags": [], "key_points": []},
                              ensure_ascii=False)
    assert len(esvc.parse_enrich_output(f"```yaml\n{long_payload}\n```")["ai_summary"]) == 120
    with pytest.raises(ValueError):
        esvc.parse_enrich_output("纯散文没有对象")


# ── 主用例：sidecar 落盘 + jsonl 逐字节不变 + 二次零 LLM（设计 §7）─────


def test_enrich_writes_sidecar_and_never_mutates_materials_jsonl(env: Path) -> None:
    row = svc.add_material(_material("keep.md"))
    before = _digest(env)
    calls: list = []
    res = esvc.enrich_materials([row["id"]], chat_fn=_ok_chat(calls))
    assert res["processed"] == 1 and res["failed"] == 0
    assert _digest(env) == before  # HITL 隔离：主库逐字节不变
    sidecar = esvc.read_enrichment(row["id"])
    assert sidecar is not None
    assert sidecar["ai_summary"] == "一段摘要。"
    assert sidecar["suggested_tags"] == ["训练"]
    assert sidecar["key_points"] == ["要点一", "要点二"]
    assert (env / "materials" / "enrich" / f"{row['id']}.json").exists()
    # 二次执行：哈希一致 → skipped_cached，零 LLM 调用
    res2 = esvc.enrich_materials([row["id"]], chat_fn=_ok_chat(calls))
    assert res2["skipped_cached"] == 1 and res2["processed"] == 0
    assert len(calls) == 1


def test_enrich_empty_and_missing(env: Path) -> None:
    empty = svc.add_material(_material("empty.md", text="短"))
    res = esvc.enrich_materials([empty["id"], "不存在的id"], chat_fn=_ok_chat([]))
    assert res["skipped_empty"] == 1 and res["processed"] == 0
    assert esvc.read_enrichment("../../etc/passwd") is None  # 路径穿越 id 拒绝
    assert esvc.read_enrichments_batch([empty["id"]]) == {}


def test_enrich_cancel_and_single_failure_resilience(env: Path) -> None:
    rows = [svc.add_material(_material(f"c{i}.md")) for i in range(3)]
    calls: list[str] = []

    def chat(messages, **_kw):  # noqa: ANN001
        body = messages[0]["content"]
        calls.append(body)
        if "c1.md" in body:
            return "坏输出不是 JSON"
        return json.dumps({"ai_summary": "摘要。", "suggested_tags": [], "key_points": []})

    class Runner:
        def __init__(self) -> None:
            self.n = 0

        def is_cancelled(self, _job_id: str) -> bool:
            self.n += 1
            return self.n > 2  # 前两次检查放行，第三次取消——保留已完成首条

    res = esvc.enrich_materials([r["id"] for r in rows], chat_fn=chat, runner=Runner(), job_id="j1")
    assert res["processed"] == 1       # 首条成功（c0）
    assert res["failed"] == 1          # c1 坏响应隔离不中断由后续取消截断验证
    assert res["cancelled"] is True    # c2 前取消，整批收束
    assert esvc.read_enrichment(rows[0]["id"]) is not None
    assert esvc.read_enrichment(rows[2]["id"]) is None


def test_enrich_budget_and_ai_error_stop(env: Path) -> None:
    rows = [svc.add_material(_material(f"b{i}.md")) for i in range(2)]

    def over_budget(messages, **_kw):  # noqa: ANN001
        raise BudgetExceeded("触顶")

    res = esvc.enrich_materials([r["id"] for r in rows], chat_fn=over_budget)
    assert res.get("budget_exceeded") is True and res["processed"] == 0

    def ai_down(messages, **_kw):  # noqa: ANN001
        raise AIError("上游不可用")

    res2 = esvc.enrich_materials([r["id"] for r in rows], chat_fn=ai_down)
    assert res2.get("ai_error") is True and res2["processed"] == 0


def test_enrich_batch_read_limit(env: Path) -> None:
    row = svc.add_material(_material("read.md"))
    esvc.enrich_materials([row["id"]], chat_fn=_ok_chat([]))
    batch = esvc.read_enrichments_batch([row["id"]] + ["x"] * 200)
    assert set(batch) == {row["id"]}


# ── L4 动作：confirm 闸门 + 参数校验 + GET 纯读 ────────────────────────


def test_enrich_actions_confirm_and_params(env: Path, tmp_path: Path) -> None:
    ctx = _StudioContext(root=Path(tmp_path))
    with pytest.raises(_HttpError) as ei:
        enrich_actions.materials_enrich_payload(ctx, {})
    assert ei.value.code == 400
    with pytest.raises(_HttpError):
        enrich_actions.materials_enrich_payload(ctx, {"confirm": True, "ids": "x"})
    with pytest.raises(_HttpError):
        enrich_actions.materials_enrich_payload(ctx, {"confirm": True, "limit": "20"})
    assert enrich_actions.enrich_batch_payload(ctx, {"ids": ["没有"]}) == {"ok": True, "items": {}}
    assert enrich_actions.ROUTES["/api/materials/enrich"] is enrich_actions.materials_enrich_payload


def test_opt10_enrich_get_without_ids_returns_recent_20(env: Path, tmp_path: Path) -> None:
    """OPT-10：GET /api/materials/enrich 不传 ?ids= 时默认返回最近 20 条预加工摘要。"""
    ctx = _StudioContext(root=Path(tmp_path))
    assert enrich_actions.enrich_batch_payload(ctx, {}) == {"ok": True, "items": {}}
    rows = [svc.add_material(_material(f"doc-{i:02d}.md", text=f"第 {i} 篇素材正文内容足够长的一段文本。")) for i in range(25)]
    esvc.enrich_materials([r["id"] for r in rows], limit=25, chat_fn=_ok_chat([]))
    res = enrich_actions.enrich_batch_payload(ctx, {})
    assert res["ok"] is True
    assert len(res["items"]) == 20
    assert all("ai_summary" in v for v in res["items"].values())
