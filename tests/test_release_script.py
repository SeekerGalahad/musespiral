"""release.sh 安全门的行为测试（2026-12-06，0.9.1 §六 #7 裁决落地）。

只锁**最容易回归、零网络依赖**的那道门：`.venv310` 缺席 + `--upload` → 必须拒绝并
非零退出（0.9.0 半截发布的防线：上传前必须有 CI 同版本的全量证据）。

**不伪造整个仓库跑 release.sh**——它前面还有文案门与 3.13 全量（11 分钟），
伪造目录会在前置门就退出，断言不到 [4/7]。改为把该判断块**按源码逐字抽出**，
在隔离环境里用 bash 真跑：这样测的仍是脚本真实逻辑（不是重写一份），且毫秒级。

抽出的边界由源码锚定：`if [ -x ".venv310/bin/python" ]; then` 起，到该 if 的
`fi` 止。若 release.sh 该段被改写，本测试会因抽不到而显式失败（哨兵断言），
不会静默变成永远绿的假测试。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

MODULE_ROOT = Path(__file__).resolve().parent.parent
RELEASE_SH = MODULE_ROOT / "scripts" / "release.sh"

_START = 'if [ -x ".venv310/bin/python" ]; then'


def _extract_venv310_block() -> str:
    """按源码抽出 [4/7] 的 venv310 判断块（含完整 if/elif/else/fi）。"""
    src = RELEASE_SH.read_text(encoding="utf-8")
    assert _START in src, (
        "release.sh 的 .venv310 判断块起点已变更或缺失——本测试需同步改写，"
        "不要让它静默通过"
    )
    start = src.index(_START)
    lines = src[start:].splitlines(keepends=True)
    depth = 0
    out: list[str] = []
    for line in lines:
        out.append(line)
        stripped = line.strip()
        if re.match(r"(if|elif)\s", stripped) or stripped.startswith("else"):
            if re.match(r"if\s", stripped) and not stripped.startswith("elif"):
                depth += 1
        if stripped == "fi":
            depth -= 1
            if depth == 0:
                return "".join(out)
    raise AssertionError("未能闭合该 if 块——源码结构已变，本测试需同步")


def _run_block(
    block: str, *, upload: str, skip: str, has_venv: bool, cwd: Path
) -> subprocess.CompletedProcess[str]:
    """在隔离 sandbox（cwd=tmp）里执行该块；用假的 .venv310/bin/python 控制「存在性」。

    cwd 必须是临时目录：该块内的 `.venv310/bin/python -m pytest` 是相对路径，
    若在真实仓库里跑会真的去跑全量测试（11 分钟 → 超时）。
    """
    harness = [
        "set -u",
        # 「存在」时用一个立即成功的假解释器，避免真跑 3.10 全量
        'if [ "$HAS_VENV" = "1" ]; then mkdir -p .venv310/bin; '
        'printf "#!/bin/sh\\nexit 0\\n" > .venv310/bin/python; chmod +x .venv310/bin/python; fi',
        block,
        'echo "REACHED_END"',
    ]
    return subprocess.run(
        ["bash", "-c", "\n".join(harness)],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=30,
        env={
            "PATH": "/usr/bin:/bin",
            "HAS_VENV": "1" if has_venv else "0",
            "UPLOAD": upload,
            "SKIP_PY310": skip,
        },
    )


def test_upload_without_venv310_is_refused(tmp_path: Path) -> None:
    """缺 .venv310 + --upload → 拒绝并非零退出。"""
    block = _extract_venv310_block()
    r = _run_block(block, upload="1", skip="0", has_venv=False, cwd=tmp_path)
    out = r.stdout + r.stderr
    assert r.returncode != 0, f"缺 .venv310 时 --upload 不应成功\n{out}"
    assert "拒绝上传" in out, f"应给出拒绝语义（可读提示）\n{out}"
    assert "REACHED_END" not in out, f"拒绝必须真退出，不能继续往下走\n{out}"


def test_dry_run_without_venv310_warns_but_continues(tmp_path: Path) -> None:
    """缺 .venv310 但只是干跑（无 --upload）→ 告警放行。"""
    block = _extract_venv310_block()
    r = _run_block(block, upload="0", skip="0", has_venv=False, cwd=tmp_path)
    out = r.stdout + r.stderr
    assert r.returncode == 0, f"干跑不应因缺 .venv310 失败\n{out}"
    assert "REACHED_END" in out, f"干跑应越过该判断继续\n{out}"
    assert "拒绝上传" not in out, f"干跑不应出现拒绝语义\n{out}"


def test_skip_py310_escape_hatch_continues(tmp_path: Path) -> None:
    """`--skip-py310` 是逃生门：缺 .venv310 时也放行（须留痕写明理由）。"""
    block = _extract_venv310_block()
    r = _run_block(block, upload="1", skip="1", has_venv=False, cwd=tmp_path)
    out = r.stdout + r.stderr
    assert r.returncode == 0, f"--skip-py310 下不应因缺 .venv310 失败\n{out}"
    assert "REACHED_END" in out, f"逃生门应放行\n{out}"
    assert "拒绝上传" not in out, f"逃生门下不应出现拒绝语义\n{out}"


def test_venv310_present_runs_full_suite_path(tmp_path: Path) -> None:
    """`.venv310` 在位 → 走真全量分支（用假解释器验证分支被选中）。"""
    block = _extract_venv310_block()
    r = _run_block(block, upload="1", skip="0", has_venv=True, cwd=tmp_path)
    out = r.stdout + r.stderr
    assert r.returncode == 0, f"假解释器 exit 0，应继续\n{out}"
    assert "REACHED_END" in out, f"应越过判断继续\n{out}"
    assert "拒绝上传" not in out and "跳过 3.10 全量" not in out, (
        f".venv310 在位时应走真全量分支，而非拒绝或跳过\n{out}"
    )
