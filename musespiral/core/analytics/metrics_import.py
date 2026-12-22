"""平台表现报表（CSV / TSV / Excel）纯解析器（HR-05，L1 Core，零 I/O）。

支持公众号、小红书、知乎、B 站及通用后台导出的中英文列名自动映射，
并将千分位数字、`万` 单位与百分比字符串归一为标准指标字典。
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any

_TITLE_KEYS = ("标题", "文章标题", "图文标题", "笔记标题", "内容标题", "title", "article_title", "name")
_READS_KEYS = ("阅读数", "阅读量", "总阅读人数", "阅读人数", "观看量", "浏览量", "播放量", "阅读", "reads", "views", "impressions")
_SHARES_KEYS = ("分享数", "转发数", "分享次数", "分享", "转发", "shares", "reposts")
_LIKES_KEYS = ("点赞数", "点赞", "在看数", "在看", "赞同数", "赞同", "likes", "upvotes")
_COMP_KEYS = ("完读率", "完整阅读率", "读完率", "completion_rate", "finish_rate")
_TS_KEYS = ("发布时间", "发文时间", "日期", "时间", "publish_time", "date", "ts", "created_at")
_PLAT_KEYS = ("平台", "渠道", "platform", "channel")

_PLATFORM_MAP = {
    "公众号": "mp",
    "微信": "mp",
    "微信公众号": "mp",
    "wechat": "mp",
    "mp": "mp",
    "小红书": "xhs",
    "xhs": "xhs",
    "知乎": "zhihu",
    "zhihu": "zhihu",
    "b站": "bilibili",
    "哔哩哔哩": "bilibili",
    "bilibili": "bilibili",
    "抖音": "douyin",
    "视频号": "channels",
}

_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _norm_header(name: object) -> str:
    return str(name or "").strip().lstrip("\ufeff").lower()


def _parse_int(raw: object) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(round(raw)) if raw >= 0 else None
    text = str(raw).strip().replace(",", "").replace(" ", "")
    if not text or text in ("-", "--", "N/A", "null", "None"):
        return None
    mult = 10000.0 if ("万" in text or text.lower().endswith("w")) else 1.0
    m = _NUM_RE.search(text)
    if not m:
        return None
    val = float(m.group(0)) * mult
    return int(round(val)) if val >= 0 else None


def _parse_rate(raw: object) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return round(val / 100.0 if val > 1.0 else val, 4) if val >= 0 else None
    text = str(raw).strip().replace(",", "")
    if not text:
        return None
    m = _NUM_RE.search(text)
    if not m:
        return None
    val = float(m.group(0))
    if "%" in text or val > 1.0:
        val /= 100.0
    return round(val, 4) if 0.0 <= val <= 1.0 else None


def _norm_platform(raw: object, default_platform: str) -> str:
    val = str(raw or "").strip().lower()
    if not val:
        return default_platform
    return _PLATFORM_MAP.get(val, val)


def _match_col(headers: list[str], candidates: tuple[str, ...]) -> int | None:
    normed = [_norm_header(h) for h in headers]
    for cand in candidates:
        c = cand.lower()
        for idx, h in enumerate(normed):
            if h == c:
                return idx
    for cand in candidates:
        c = cand.lower()
        for idx, h in enumerate(normed):
            if c in h:
                return idx
    return None


def _normalize_table(
    headers: list[str],
    data_rows: list[list[Any]],
    *,
    default_platform: str = "mp",
) -> list[dict[str, Any]]:
    t_idx = _match_col(headers, _TITLE_KEYS)
    r_idx = _match_col(headers, _READS_KEYS)
    s_idx = _match_col(headers, _SHARES_KEYS)
    l_idx = _match_col(headers, _LIKES_KEYS)
    c_idx = _match_col(headers, _COMP_KEYS)
    ts_idx = _match_col(headers, _TS_KEYS)
    p_idx = _match_col(headers, _PLAT_KEYS)
    if t_idx is None:
        raise ValueError("未找到标题列（支持：标题 / 文章标题 / 笔记标题 / title）")
    if r_idx is None and s_idx is None and l_idx is None:
        raise ValueError("未找到表现指标列（支持：阅读数 / 分享数 / 点赞数 / reads / shares）")

    out: list[dict[str, Any]] = []
    for row in data_rows:
        def _cell(i: int | None) -> Any:
            return row[i] if (i is not None and i < len(row)) else None

        title = str(_cell(t_idx) or "").strip()
        if not title:
            continue
        reads = _parse_int(_cell(r_idx))
        shares = _parse_int(_cell(s_idx))
        likes = _parse_int(_cell(l_idx))
        if reads is None and shares is None and likes is None:
            continue
        item: dict[str, Any] = {
            "title": title,
            "platform": _norm_platform(_cell(p_idx), default_platform),
        }
        if reads is not None:
            item["reads"] = reads
        if shares is not None:
            item["shares"] = shares
        if likes is not None:
            item["likes"] = likes
        comp = _parse_rate(_cell(c_idx))
        if comp is not None:
            item["completion_rate"] = comp
        ts_val = str(_cell(ts_idx) or "").strip()
        if ts_val:
            item["ts"] = ts_val.replace("/", "-")
        out.append(item)
    return out


def parse_metrics_csv(text: str, *, default_platform: str = "mp") -> list[dict[str, Any]]:
    """解析 CSV/TSV 平台表现文本。"""
    cleaned = str(text or "").lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("报表内容为空")
    first_line = cleaned.splitlines()[0]
    delimiter = "\t" if first_line.count("\t") > first_line.count(",") else ","
    reader = csv.reader(io.StringIO(cleaned), delimiter=delimiter)
    rows = [r for r in reader if any(str(c).strip() for c in r)]
    if len(rows) < 2:
        raise ValueError("报表至少需要表头和一行数据")
    return _normalize_table(rows[0], rows[1:], default_platform=default_platform)


def parse_metrics_xlsx(raw_bytes: bytes, *, default_platform: str = "mp") -> list[dict[str, Any]]:
    """解析 Excel (.xlsx) 平台表现报表（依赖可选 openpyxl）。"""
    if not raw_bytes:
        raise ValueError("Excel 文件为空")
    try:
        import openpyxl  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ValueError("当前环境未安装 openpyxl，请先导出为 CSV 格式导入") from exc
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    try:
        ws = wb.active
        if ws is None:
            raise ValueError("Excel 工作簿为空")
        rows = [list(r) for r in ws.iter_rows(values_only=True) if any(c is not None and str(c).strip() for c in r)]
    finally:
        wb.close()
    if len(rows) < 2:
        raise ValueError("Excel 报表至少需要表头和一行数据")
    headers = [str(c or "").strip() for c in rows[0]]
    return _normalize_table(headers, rows[1:], default_platform=default_platform)
