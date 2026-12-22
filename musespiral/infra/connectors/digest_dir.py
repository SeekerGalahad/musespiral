"""通用本地简报目录连接器（Digest Dir，type_id="digest_dir"，L2）。

能力与安全红线：
  - capabilities = {"pull", "brief"}：支持 `#sources` 刷新拉取与 `#home` 今日简报直显
  - 内置预设：Obsidian Daily Notes / 中文分级资讯雷达 / 通用 Markdown 简报
  - AR-5 扫描守卫：仅扫描顶层单层目录、日期降序硬上限 365 篇、符号链接逃逸硬拒绝
  - 双层防敏：不可绕过的基线防敏 + 用户 exclude_patterns + `.musespiralignore`
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any

from .digest_engine import (
    DEFAULT_EXCLUDE_PATTERNS,
    VALID_PARSERS,
    DigestProfile,
    is_excluded_digest_path,
    is_sensitive_digest_path,
    parse_digest_markdown,
    parse_ignore_lines,
)
from .spec import (
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    PresetSpec,
    reject_plaintext_secrets,
)

MAX_DIGEST_SCAN_FILES = 365
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DIGEST_DIR_SPEC = ConnectorSpec(
    type_id="digest_dir",
    name="本地简报目录（Digest Dir）",
    gets="每日简报与笔记条目",
    hint="挂载任意本地 Markdown 日报目录（如 Obsidian Daily Notes、资讯雷达、RSS 每日摘要），自动出现在首页今日简报。",
    net=False,
    mtype="radar_signal",
    capabilities=frozenset({"pull", "brief"}),
    security_policy="local_fs",
    addable=True,
    fields=(
        FieldSpec(
            key="path",
            label="简报目录路径",
            kind="path",
            required=True,
            placeholder="/Users/you/Obsidian/Daily",
            help="本地存放每日 Markdown 简报的文件夹绝对路径（仅扫描顶层单层，不递归）。",
        ),
        FieldSpec(
            key="parser",
            label="解析模式",
            kind="select",
            required=False,
            default="auto",
            options=("auto", "generic_md", "tiered_cn"),
            help="auto 自动识别分级雷达或通用 Markdown；Obsidian 日报可选 generic_md。",
        ),
        FieldSpec(
            key="file_glob",
            label="文件匹配模式",
            kind="text",
            required=False,
            default="*.md",
            placeholder="*.md",
            help="顶层文件名 glob（默认 *.md）。",
            advanced=True,
        ),
        FieldSpec(
            key="date_regex",
            label="日期提取正则",
            kind="text",
            required=False,
            default=r"(\d{4}-\d{2}-\d{2})",
            placeholder=r"(\d{4}-\d{2}-\d{2})",
            help="从文件名提取 YYYY-MM-DD 日期的正则表达式。",
            advanced=True,
        ),
        FieldSpec(
            key="exclude_patterns",
            label="额外排除模式",
            kind="textarea",
            required=False,
            placeholder="99-*\n*draft*",
            help="每行一条 glob 模式（敏感归档基线过滤始终强制生效，不可关闭）。",
            advanced=True,
        ),
    ),
    presets=(
        PresetSpec(
            id="obsidian_daily",
            label="Obsidian Daily Notes",
            description="匹配 YYYY-MM-DD.md，自动提取 ## 段落与链接条目",
            defaults={
                "parser": "generic_md",
                "file_glob": "*.md",
                "date_regex": r"(\d{4}-\d{2}-\d{2})",
            },
        ),
        PresetSpec(
            id="cn_radar_digest",
            label="中文分级资讯雷达",
            description="匹配 资讯雷达-YYYY-MM-DD.md（今日综述 + S/A/B 级）",
            defaults={
                "parser": "tiered_cn",
                "file_glob": "资讯雷达-*.md",
                "date_regex": r"(\d{4}-\d{2}-\d{2})",
            },
        ),
        PresetSpec(
            id="generic_markdown",
            label="通用 Markdown 简报",
            description="自动识别格式（支持 frontmatter 与 .musespiralignore）",
            defaults={
                "parser": "auto",
                "file_glob": "*.md",
                "date_regex": r"(\d{4}-\d{2}-\d{2})",
            },
        ),
    ),
)


def _parse_exclude_patterns(raw: Any) -> tuple[str, ...]:
    if raw is None or raw == "":
        return DEFAULT_EXCLUDE_PATTERNS
    if isinstance(raw, str):
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
    elif isinstance(raw, (list, tuple)):
        lines = [str(x).strip() for x in raw if str(x).strip()]
    else:
        raise ValueError("exclude_patterns 必须是字符串或字符串列表")
    merged = list(DEFAULT_EXCLUDE_PATTERNS)
    for pat in lines:
        if pat not in merged:
            merged.append(pat)
    return tuple(merged)


def profile_from_config(cfg: dict[str, Any]) -> DigestProfile:
    file_glob = str(cfg.get("file_glob") or "*.md").strip() or "*.md"
    date_regex = str(cfg.get("date_regex") or r"(\d{4}-\d{2}-\d{2})").strip() or r"(\d{4}-\d{2}-\d{2})"
    parser = str(cfg.get("parser") or "auto").strip() or "auto"
    if parser not in VALID_PARSERS:
        raise ValueError(f"不支持的 digest_dir parser: {parser!r}（可选: {', '.join(VALID_PARSERS)}）")
    try:
        re.compile(date_regex)
    except re.error as exc:
        raise ValueError(f"date_regex 正则语法无效: {exc}") from None
    excludes = _parse_exclude_patterns(cfg.get("exclude_patterns"))
    return DigestProfile(
        file_glob=file_glob,
        date_regex=date_regex,
        exclude_patterns=excludes,
        parser=parser,  # type: ignore[arg-type]
    )


def _load_dir_ignore(base_dir: Path) -> tuple[str, ...]:
    ignore_file = base_dir / ".musespiralignore"
    if not ignore_file.is_file():
        return ()
    try:
        resolved = ignore_file.resolve()
        if not resolved.is_relative_to(base_dir.resolve()):
            return ()
        return parse_ignore_lines(resolved.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return ()


def safe_resolve_digest_file(base_dir: Path, entry: Path) -> Path:
    """校验候选文件未通过符号链接逃逸出 base_dir 且未命中基线敏感路径（AR-5）。"""
    base_resolved = base_dir.resolve()
    if is_sensitive_digest_path(str(entry)) or is_sensitive_digest_path(entry.name):
        raise ValueError(f"敏感归档路径已硬拒绝: {entry.name}")
    resolved = entry.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise ValueError(f"符号链接越界已硬拒绝: {entry.name}")
    if is_sensitive_digest_path(str(resolved)):
        raise ValueError(f"敏感归档路径已硬拒绝: {resolved.name}")
    return resolved


def scan_digest_files(
    base_dir: Path,
    profile: DigestProfile,
    *,
    max_files: int = MAX_DIGEST_SCAN_FILES,
) -> list[tuple[str, Path]]:
    """顶层单层安全扫描简报文件：按日期降序排序并硬截断至 365 篇（AR-5）。"""
    if is_sensitive_digest_path(str(base_dir)):
        raise ValueError(f"敏感归档路径已硬拒绝，禁止读取或导入: {base_dir.name}")
    if not base_dir.is_dir():
        return []
    base_resolved = base_dir.resolve()
    extra_ignore = _load_dir_ignore(base_resolved)
    date_pat = re.compile(profile.date_regex)
    rows: list[tuple[str, Path]] = []
    for entry in sorted(base_resolved.iterdir()):
        # AR-5：仅扫描顶层单层常规文件（不递归子目录）
        if entry.is_dir() and not entry.is_symlink():
            continue
        name = entry.name
        if not fnmatch.fnmatch(name, profile.file_glob):
            continue
        if is_excluded_digest_path(
            name, exclude_patterns=profile.exclude_patterns, extra_ignore=extra_ignore
        ):
            continue
        try:
            resolved = safe_resolve_digest_file(base_resolved, entry)
        except ValueError:
            continue
        if not resolved.is_file():
            continue
        dm = date_pat.search(name)
        if not dm:
            continue
        day = dm.group(1) if dm.groups() else dm.group(0)
        if not _ISO_DATE_RE.fullmatch(day):
            continue
        rows.append((day, resolved))
    rows.sort(key=lambda pair: (pair[0], pair[1].name), reverse=True)
    cap = max(1, min(int(max_files), MAX_DIGEST_SCAN_FILES))
    return rows[:cap]


class DigestDirConnector:
    """本地简报目录连接器（支持 pull + brief 能力）。"""

    spec: ConnectorSpec = DIGEST_DIR_SPEC

    def normalize_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> dict[str, Any]:
        out = dict(cfg) if isinstance(cfg, dict) else {}
        out.setdefault("parser", "auto")
        out.setdefault("file_glob", "*.md")
        out.setdefault("date_regex", r"(\d{4}-\d{2}-\d{2})")
        return out

    def validate_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> None:
        reject_plaintext_secrets(cfg)
        if "base" in cfg:
            raise ValueError("type=digest_dir 源不接受 config.base")
        raw_path = cfg.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError("digest_dir 源必须配置 config.path（本地简报目录绝对路径）")
        if is_sensitive_digest_path(raw_path):
            raise ValueError(f"敏感归档路径已硬拒绝: {raw_path}")
        profile_from_config(cfg)

    def probe(
        self,
        cfg: dict[str, Any],
        ctx: ConnectorContext,
        *,
        alias: str | None = None,
    ) -> dict[str, Any]:
        self.validate_config(cfg, alias=alias)
        base_dir = Path(str(cfg["path"])).expanduser()
        if not base_dir.is_dir():
            return {
                "ok": True,
                "state": "down",
                "checked": "简报目录扫描",
                "detail": f"找不到这个目录：{cfg['path']}",
            }
        profile = profile_from_config(cfg)
        files = scan_digest_files(base_dir, profile)
        return {
            "ok": True,
            "state": "ok",
            "checked": "简报目录扫描",
            "detail": f"目录可用，发现 {len(files)} 篇合规日期简报。",
        }

    def check_health(self, source: dict[str, Any], ctx: ConnectorContext) -> str:
        cfg = source.get("config") or {}
        try:
            self.validate_config(cfg)
        except ValueError:
            return "down"
        base_dir = Path(str(cfg["path"])).expanduser()
        return "ok" if base_dir.is_dir() else "down"

    def pull(
        self,
        source: dict[str, Any],
        ctx: ConnectorContext,
        *,
        articles_root: Any = None,
    ) -> dict[str, Any]:
        raise NotImplementedError("内置源拉取由 services.ingest_service 统一编排")

    def push(self, source: dict[str, Any], payload: dict[str, Any], ctx: ConnectorContext) -> dict[str, Any]:
        raise ValueError("连接器 'digest_dir' 不支持 push 反哺能力")


def read_digest_file(
    base_dir: Path, profile: DigestProfile, *, source_id: str, date: str | None = None
) -> tuple[Path, dict[str, Any]]:
    """从受控目录中读取指定日期或最新简报并解析为统一结构。"""
    files = scan_digest_files(base_dir, profile)
    if date:
        day = str(date).strip()
        if not _ISO_DATE_RE.fullmatch(day):
            raise ValueError(f"date 须为 YYYY-MM-DD 格式: {day!r}")
        chosen = next((p for d, p in files if d == day), None)
        if chosen is None:
            raise ValueError(f"未找到指定日期的简报文件: {day}")
    else:
        if not files:
            raise ValueError(f"目录内未找到合规日期简报（{profile.file_glob}）: {base_dir}")
        chosen = files[0][1]
    resolved = safe_resolve_digest_file(base_dir, chosen)
    parsed = parse_digest_markdown(
        resolved.read_text(encoding="utf-8"),
        source_name=resolved.name,
        source_id=source_id,
        profile=profile,
    )
    return resolved, parsed
