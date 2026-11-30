"""提示词记录存储（W1，L1）——`media_prompts.d` 的目录读写/原子写/路径收敛。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§4.2（目录表）、
§五（infra 职责=「目录读写、原子写、路径收敛」）、§八（「ID 走 kebab 正则，
路径收敛（照 visual_service._preset_path 的做法）；原子写」）。

    ~/.musespiral/media_prompts.d/<id>.json     提示词记录（永久；进备份）
    ~/.musespiral/media_prompts.d/_index.json   派生索引（标签计数/更新时间；可随时删）

三条纪律：
  - **原子写复用** `infra/storage/filesystem.atomic_write_bytes`（单一实现，
    不另写 tmp+replace 副本）；写失败由它清理半写产物；
  - **路径收敛**在 `record_path`：非 kebab 形状（或含下划线前缀）的 id 直接
    ValueError，绝不拼出 `../` 或 `_index.json` 这类路径。形状与
    `core/prompts/model.py` 的 kebab 规则同形——infra 不得 import core
    （架构门规则 4），所以这里独立一份；**合法 id 的最终裁决仍在 services 层**
    的 `core.prompts.model.validate_id`（两处同形状，防的是不同的事：这里防
    穿越，那里防业务脏数据）；
  - **读侧宽容**：人工可编辑的 JSON，坏文件/坏 JSON 一律返回 None，读侧永不崩
    （与 booksource_store 同纪律）。归一与校验归上游（读 `normalize_record`、
    写 `validate_record`）。

`_index.json` 是**派生**面：删掉它下次 `list` 自动重建；`record_paths()` 因此
排除下划线前缀文件，否则索引会被当成一条记录去解析。

W4 起步模板（§4.4「包内自写的少量 JSON」）：模板随包分发，落在
`core/prompts/seed_data/<模板 id>.json`，一个文件一条、形状就是记录（时间戳与
来源不写，落盘时由 core 的 `prepare_item` 补）。读取在本层（`read_seed_templates`）
——core/prompts 是零 I/O 的纯层，不自己读自己旁边的数据；定位走
`importlib.resources`（与 core/content/themes.py 读 themes_data 同一做法），所以
zip 安装态同样读得到。按**顶层包名**定位而不是 `musespiral.core.prompts`：
infra 不 import core（规则 4），路径是数据的位置，不是代码依赖。
"""
from __future__ import annotations

import json
import re
from importlib import resources
from pathlib import Path
from typing import Any

from .. import config
from .storage.filesystem import atomic_write_bytes

# 目录名（config.home_dir() 下；§4.2：`prompts.d` 已被 LLM 任务模板占用）
PROMPTS_SUBDIR = "media_prompts.d"
# 派生索引文件名（下划线前缀=非记录，record_paths 排除）
INDEX_FILE = "_index.json"
# 随包起步模板目录（相对包根；pyproject 的 package-data 同一条 glob 收进 wheel）
SEED_DATA_PARTS: tuple[str, ...] = ("core", "prompts", "seed_data")

# kebab 形状（与 core/prompts/model.py 的 _KEBAB_RE 同形；见模块 docstring）
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def prompts_dir() -> Path:
    """记录目录 `~/.musespiral/media_prompts.d`（随 MUSESPIRAL_HOME 复位）。"""
    return config.home_dir() / PROMPTS_SUBDIR


def index_path() -> Path:
    """派生索引路径（同目录，下划线前缀）。"""
    return prompts_dir() / INDEX_FILE


def record_path(pid: Any) -> Path:
    """记录文件路径——**路径收敛的唯一入口**（非 kebab → ValueError，不建目录）。

    拒绝面：非字符串 / 空 / 首尾连字符 / 连续连字符 / 含大写或中文 / 以下划线
    开头（索引与隐藏文件）。拿不到合法形状就不拼路径，调用方无从绕过。
    """
    text = pid.strip() if isinstance(pid, str) else ""
    if not _KEBAB_RE.match(text):
        raise ValueError(f"提示词 id 非法: {pid!r}（须 kebab 形态，如 article-hero-1）")
    return prompts_dir() / f"{text}.json"


def record_paths() -> list[Path]:
    """全部记录文件（按文件名升序）：排除下划线前缀与 `.tmp` 半写产物。"""
    directory = prompts_dir()
    if not directory.is_dir():
        return []
    return [
        path
        for path in sorted(directory.glob("*.json"))
        if not path.name.startswith("_") and not path.name.endswith(".tmp")
    ]


def read_json(path: Path) -> Any:
    """宽容读：缺失/坏 JSON/非 UTF-8 → None（人工可编辑文件，读侧永不崩）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def write_json(path: Path, obj: Any) -> Path:
    """JSON 原子写（父目录自建；缩进 2 与 booksource_store 同款，便于人工编辑）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    atomic_write_bytes(path, payload.encode("utf-8"))
    return path


def delete_file(path: Path) -> bool:
    """删除一个文件；本来就不在 → False（调用方据此区分「删掉了」与「早没了」）。"""
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except IsADirectoryError:  # pragma: no cover - 调用方恒传记录路径
        return False


def read_index() -> dict[str, Any] | None:
    """读派生索引；缺失/坏内容 → None（不可信即当没有，下次重建）。"""
    raw = read_json(index_path())
    return raw if isinstance(raw, dict) else None


def write_index(payload: dict[str, Any]) -> Path:
    """写派生索引（与记录同目录，走同一原子写）。"""
    return write_json(index_path(), payload)


# ── 随包起步模板（W4，§4.4）──────────────────────────────────────────


def seed_dir() -> Any:
    """起步模板目录（`Traversable`：目录形态随安装方式变，只用 iterdir/read_text）。"""
    return resources.files("musespiral").joinpath(*SEED_DATA_PARTS)


def read_seed_templates() -> list[dict[str, Any]]:
    """读全部起步模板（文件名序）。

    **坏模板不静默丢弃**（评审 2026-11-30 第 2 条）：`{"id": …}` 以外的坏 JSON 也
    作为一个条目返回，由 `core.prompts.transfer.prepare_item` 报出可读错——否则
    「6 条」会静默变成 5 条并回 `{ok:true}`，用户无从判断是装包坏了还是本来就少。
    目录整个缺失 → 空列表（由服务层报「起步模板缺失」）。

    目录枚举兜 `(OSError, ValueError)`：`zipfile.Path.iterdir()` 在目录不存在时抛
    的是 `ValueError("Can't listdir a file")`，不是 `OSError`（评审 2026-11-30 第 4
    条实测）——只兜 `OSError` 会让「装包缺 seed_data」变成 500。
    """
    base = seed_dir()
    try:
        names = sorted(
            entry.name for entry in base.iterdir() if entry.name.endswith(".json")
        )
    except (OSError, ValueError):   # 目录缺失（package-data 漏装 / zip 安装态）或不可迭代
        return []
    out: list[dict[str, Any]] = []
    for name in names:
        raw = read_json(base.joinpath(name))
        if isinstance(raw, dict):
            out.append(raw)
            continue
        # 坏模板不静默丢：以带文件名的错误条目返回，`seed_templates` 据此报可读错
        # （第 2 条：静默少载会让「6 条」变成 5 条而用户无从判断）
        out.append({"seed_file": name, "seed_error": "不是合法的 JSON 对象"})
    return out
