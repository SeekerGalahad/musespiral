"""materials.jsonl 压缩维护测试（P0-3b，services/materials/compact.py）。

正典=docs/项目方案/musespiral/musespiral-拆书与素材架构补强-P0P1-详细设计
-2026-12-10.md §3.2 B2 + §7 必备用例。覆盖：triage 膨胀后压实（行数显著
下降）+ 读面逐字段不变量 + .bak 备份滚动（保 5 份）；阈值门（小库零写盘）
与 force；空库；墓碑语义（压缩后已删素材不复活——add_many 依赖墓碑在册）；
显式 home_dir 隔离；写锁串行化（并发追加不丢）；L4 动作（confirm 闸门）与
CLI 面。MUSESPIRAL_HOME 指 tmp 隔离；钩子走 conftest 默认 off（零 embed）。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from click.testing import CliRunner

from musespiral.core.materials import model
from musespiral.services import materials_service as svc
from musespiral.services.materials import compact as compact_mod
from musespiral.services.materials import compact_materials


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


def _material(uri: str, **overrides) -> dict:
    base = {
        "mtype": "text",
        "source_id": "kb",
        "uri": uri,
        "title": uri,
        "payload": {"text": f"正文：{uri}"},
        "fetched_at": "2026-12-10T10:00:00",
    }
    base.update(overrides)
    return model.make_material(**base)


def _lines(env: Path) -> list[dict]:
    path = env / "materials" / "materials.jsonl"
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _baks(env: Path) -> list[Path]:
    return sorted((env / "materials").glob("materials.jsonl.bak.*"))


def _snapshot() -> tuple:
    """全库读面快照（压缩不变量的断言面）。"""
    listed = svc.list_materials()
    ids = [m["id"] for m in listed]
    return listed, svc.deleted_ids(), {mid: svc.get_detail(mid) for mid in ids}


# ── 主用例：膨胀 → 压实 → 读面不变量 → 备份滚动（设计 §7 必备）──────────


def test_compact_materials_preserves_state_and_backups(env: Path) -> None:
    """triage 膨胀后压缩行数显著下降、生成 .bak 且超过 5 份滚动清理、
    压缩前后全库读面逐字段相等。"""
    keep = [svc.add_material(_material(f"m{i}.md")) for i in range(3)]
    gone = svc.add_material(_material("gone.md"))
    svc.delete_material(gone["id"])
    # 30 次 triage 翻转膨胀（每次追加全量新行——追加式素材库的历史冗余来源）；
    # (i // 2) % 2 使每条素材的相继更新值恒翻转（同值不追加——幂等面）
    for i in range(30):
        svc.update_triage(keep[i % 2]["id"], {"starred": (i // 2) % 2 == 0})
    raw_lines = len(_lines(env))
    assert raw_lines == 4 + 1 + 30  # 4 落库 + 1 墓碑 + 30 次分诊追加
    before = _snapshot()

    # 阈值门先行：34 行 < 100 行地板 → 自然态跳过（零写盘）
    raw_bytes = (env / "materials" / "materials.jsonl").read_bytes()
    gate = compact_materials(home_dir=env)
    assert gate["compacted"] is False and gate["reason"] == "below_threshold"
    assert (env / "materials" / "materials.jsonl").read_bytes() == raw_bytes

    result = compact_materials(home_dir=env, force=True)
    assert result["compacted"] is True
    assert result["before_lines"] == raw_lines
    assert result["after_lines"] == 4  # 3 活跃终态 + 1 唯一墓碑
    assert result["active_count"] == 3
    assert result["bytes_saved"] > 0
    assert len(_lines(env)) == 4  # 文件行数 = 终态行数
    after = _snapshot()
    assert after == before  # 全库读面逐字段相等（list/deleted/detail）
    assert len(_baks(env)) == 1 and _baks(env)[0].name == result["backup"]

    # 连续 force 压缩 7 次 → 备份超 5 份滚动清理，只保最近 5 份
    for _ in range(7):
        compact_materials(home_dir=env, force=True)
    assert len(_baks(env)) == compact_mod.MAX_COMPACT_BACKUPS == 5


# ── 阈值与空库 ──────────────────────────────────────────────────────


def test_compact_natural_threshold_with_inflated_library(env: Path) -> None:
    """自然（非 force）压缩：行数越 max(100, kept*min_ratio) 才动盘；
    min_ratio 抬高可显式抑制。"""
    rows = [model.make_material(mtype="text", source_id="kb", uri=f"n{i}.md",
                                title=f"n{i}", payload={"text": f"正文{i}"},
                                fetched_at="2026-12-10T10:00:00") for i in range(60)]
    svc.add_many(rows)
    for i in range(65):  # 单素材 65 次翻转 → 60 + 65 = 125 行
        svc.update_triage(rows[0]["id"], {"starred": i % 2 == 0})
    assert len(_lines(env)) == 125
    # min_ratio 抬高 → below_threshold 零写盘
    gate = compact_materials(home_dir=env, min_ratio=1000.0)
    assert gate["compacted"] is False and gate["reason"] == "below_threshold"
    # 默认阈值（max(100, 61*2)=122 ≤ 125）→ 自然压缩
    result = compact_materials(home_dir=env)
    assert result["compacted"] is True
    assert result["after_lines"] == 60 and result["active_count"] == 60


def test_compact_missing_file_returns_empty(env: Path) -> None:
    assert compact_materials(home_dir=env) == {
        "ok": True,
        "compacted": False,
        "reason": "empty",
        "raw_lines": 0,
        "active_count": 0,
    }


def test_compact_explicit_home_dir_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """home_dir 显式参数：与 MUSESPIRAL_HOME 互不串扰（多实例隔离惯例）。"""
    home_a = tmp_path / "a"
    home_b = tmp_path / "b"
    home_a.mkdir()
    home_b.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home_a))
    svc.add_material(_material("a.md"))  # 落在默认 home（a）
    assert compact_materials(home_dir=home_b)["reason"] == "empty"  # b 无库
    assert (home_a / "materials" / "materials.jsonl").exists()  # a 原样


# ── 墓碑语义（add_many 的「已删重采不复活」依赖墓碑在册）────────────────


def test_compact_preserves_tombstone_no_revive(env: Path) -> None:
    row = svc.add_material(_material("gone.md"))
    mid = row["id"]
    svc.delete_material(mid)
    assert compact_materials(home_dir=env, force=True)["compacted"] is True
    assert svc.deleted_ids() == {mid}  # 墓碑行压缩后仍在册
    assert svc.get_material(mid) is None
    again = svc.add_many([_material("gone.md")])  # 同 id 重采
    assert again == {"added": 0, "skipped": 1}  # 墓碑不复活
    assert svc.get_material(mid) is None


# ── 写锁串行化（crud._WRITE_LOCK 共享；压缩窗口不丢并发追加）────────────


def test_compact_concurrent_appends_no_lost_update(env: Path) -> None:
    """压缩（读→备份→原子替换）与并发 add 互斥：终态素材一条不丢。"""
    from musespiral.services.materials import crud

    assert compact_mod._WRITE_LOCK is crud._WRITE_LOCK  # 同一把锁（设计契约）
    base = [model.make_material(mtype="text", source_id="kb", uri=f"base{i}.md",
                                title=f"base{i}", payload={"text": f"正文{i}"},
                                fetched_at="2026-12-10T10:00:00") for i in range(50)]
    svc.add_many(base)
    added_ids: list[str] = []
    lock = threading.Lock()

    def writer() -> None:
        for i in range(20):
            row = svc.add_material(_material(f"conc{i}.md"))
            with lock:
                added_ids.append(row["id"])

    def compactor() -> None:
        for _ in range(3):
            compact_materials(home_dir=env, force=True)

    t1 = threading.Thread(target=writer)
    t2 = threading.Thread(target=compactor)
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    listed = {m["id"] for m in svc.list_materials()}
    assert listed == {r["id"] for r in base} | set(added_ids)  # 零丢失
    assert len(added_ids) == 20


# ── L4 面：动作（confirm 闸门）与 CLI ────────────────────────────────


def test_compact_action_confirm_gate_and_payload(env: Path) -> None:
    from musespiral.studio import materials_compact_actions as actions
    from musespiral.studio.security import _HttpError, _StudioContext

    assert list(actions.ROUTES) == ["/api/materials/compact"]
    ctx = _StudioContext(root=env)
    svc.add_material(_material("a.md"))
    with pytest.raises(_HttpError, match="confirm"):  # 缺 confirm → 400（人审闸门）
        actions.materials_compact_payload(ctx, {})
    with pytest.raises(_HttpError, match="布尔"):  # force 非布尔 → 400
        actions.materials_compact_payload(ctx, {"confirm": True, "force": "yes"})
    out = actions.materials_compact_payload(ctx, {"confirm": True, "force": True})
    assert out["ok"] is True and out["compacted"] is True and out["after_lines"] == 1


def test_materials_cli_compact(env: Path) -> None:
    from musespiral.commands.materials_cmds import materials

    svc.add_material(_material("a.md"))
    runner = CliRunner()
    result = runner.invoke(materials, ["compact"])
    assert result.exit_code == 0 and "跳过" in result.output  # 小库阈值跳过
    result = runner.invoke(materials, ["compact", "--force"])
    assert result.exit_code == 0 and "已压缩" in result.output and "备份" in result.output
