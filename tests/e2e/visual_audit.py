"""Playwright 只读视觉与视频亮度机器门核心引擎（v1.1.x 模块 A）。

覆盖规则：
  - V-01 (Hard): 零外联（非 127.0.0.1/localhost）+ 零 console.error / pageerror
  - V-02 (Hard): 零横向溢出（scrollWidth <= innerWidth）+ #book 1280×800 防折行
  - V-03 (Hard): WCAG AA 文本对比度（正文 >= 4.5:1，大字 >= 3.0:1，含截图采样回退）
  - V-04 (Hard): 可见交互热区尺寸（>= 24×24px）与中心点防遮挡（elementFromPoint）
  - V-05 (Hard): 脏文本与占位符泄露（Traceback/KeyError/undefined/NaN/[object Object]/{{slot}}/&quot;）
  - V-06 (Soft): 反「AI 廉价感」结构门（卡片嵌套 > 3 层、导航/工具栏裸 Emoji 替代图标）
  - V-07 (Hard): 视频转场逐帧亮度防黑屏（ffmpeg signalstats YAVG）
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageDraw

from musespiral.infra import video_encode

ALLOWLIST_PATH = Path(__file__).with_name("visual_allowlist.json")

VIEWPORTS: dict[str, dict[str, int]] = {
    "1440x900": {"width": 1440, "height": 900},
    "1280x800": {"width": 1280, "height": 800},
}

THEMES: tuple[str, ...] = ("light", "dark")

PRIMARY_ROUTES: tuple[str, ...] = (
    "#home",
    "#material",
    "#compose",
    "#design",
    "#publish",
    "#insight",
    "#settings",
    "#book",
    "#design?tab=dna",
    "#design?tab=video",
    "#prompts",
)

LEGACY_HASH_ROUTES: tuple[str, ...] = (
    "#queue",
    "#dashboard",
    "#discover",
    "#plugin-pipeline",
    "#manuscript",
    "#sources",
    "#books",
    "#reader",
    "#article",
    "#book",
    "#prompts",
    "#plugins",
    "#plugin-run",
    "#settings",
)


@dataclass
class Finding:
    rule: str
    severity: str  # "FAIL" | "WARN"
    message: str
    selector: str = ""
    bbox: dict[str, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
        }
        if self.selector:
            out["selector"] = self.selector
        if self.bbox:
            out["bbox"] = self.bbox
        return out


@dataclass
class AllowlistState:
    active: list[dict[str, Any]] = field(default_factory=list)
    expired: list[dict[str, Any]] = field(default_factory=list)


def load_allowlist(path: Path = ALLOWLIST_PATH, *, today: _dt.date | None = None) -> AllowlistState:
    """加载视觉门白名单并校验到期日；超期条目进 expired（由门禁直接 Hard FAIL）。"""
    cur_date = today or _dt.date.today()
    if not path.is_file():
        return AllowlistState()
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries = raw.get("entries") or []
    state = AllowlistState()
    for entry in entries:
        exp_str = str(entry.get("expires_on") or "").strip()
        try:
            exp_date = _dt.date.fromisoformat(exp_str)
        except ValueError:
            state.expired.append({**entry, "_error": f"非法 expires_on: {exp_str!r}"})
            continue
        if exp_date < cur_date:
            state.expired.append({**entry, "_error": f"白名单豁免已于 {exp_str} 过期"})
        else:
            state.active.append(entry)
    return state


def _is_allowlisted(rule: str, selector: str, allowlist: AllowlistState) -> bool:
    for item in allowlist.active:
        if item.get("rule") == rule and item.get("selector") and item["selector"] in selector:
            return True
    return False


def _is_local_request(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme in ("data", "blob", "about"):
        return True
    return parsed.hostname in ("127.0.0.1", "localhost", "::1")


# ---- V-07: 视频亮度防黑屏门 --------------------------------------------------


def measure_video_yavg(mp4_path: Path) -> list[float]:
    """调用真实 ffmpeg signalstats 统计 MP4 逐帧 YAVG（0~255）。"""
    ffmpeg = video_encode.find_binary("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未找到本机 ffmpeg，无法执行 V-07 视频亮度校验")
    proc = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-vf",
            "signalstats,metadata=print:file=-",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg signalstats 失败: {proc.stderr[:300]}")
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    return [
        float(m.group(1))
        for m in re.finditer(r"lavfi\.signalstats\.YAVG=([0-9]+(?:\.[0-9]+)?)", combined)
    ]


def check_video_luminance(mp4_path: Path) -> list[Finding]:
    """V-07：验证明亮帧占比 >= 90% 且中点帧 YAVG >= 100。"""
    yavgs = measure_video_yavg(mp4_path)
    findings: list[Finding] = []
    if len(yavgs) < 5:
        findings.append(Finding("V-07", "FAIL", f"视频采样帧数过少: {len(yavgs)}"))
        return findings
    bright_ratio = sum(1 for y in yavgs if y > 100.0) / len(yavgs)
    mid_y = yavgs[len(yavgs) // 2]
    if bright_ratio < 0.90:
        findings.append(
            Finding(
                "V-07",
                "FAIL",
                f"视频明亮帧占比 {bright_ratio:.1%} < 90%（疑似转场黑屏回归）",
            )
        )
    if mid_y < 100.0:
        findings.append(Finding("V-07", "FAIL", f"视频中点帧亮度过低 YAVG={mid_y:.1f} < 100"))
    return findings


# ---- V-03 对比度辅助（含截图像素采样回退） -----------------------------------


def _rel_luminance(r: float, g: float, b: float) -> float:
    def _lin(c: float) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(rgb1: tuple[float, float, float], rgb2: tuple[float, float, float]) -> float:
    l1 = _rel_luminance(*rgb1)
    l2 = _rel_luminance(*rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _pixel_fallback_contrast(
    png_bytes: bytes, bbox: dict[str, float], fg_rgb: tuple[float, float, float]
) -> float | None:
    """遇渐变/毛玻璃背景时，对截图对应 bbox 边缘像素采样计算近似有效背景对比度。"""
    try:
        img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        w, h = img.size
        x0 = max(0, min(w - 1, int(bbox["x"])))
        y0 = max(0, min(h - 1, int(bbox["y"])))
        x1 = max(x0 + 1, min(w, int(bbox["x"] + bbox["width"])))
        y1 = max(y0 + 1, min(h, int(bbox["y"] + bbox["height"])))
        pts = [
            img.getpixel((x0, y0)),
            img.getpixel((max(x0, x1 - 1), y0)),
            img.getpixel((x0, max(y0, y1 - 1))),
            img.getpixel((max(x0, x1 - 1), max(y0, y1 - 1))),
        ]
        avg_bg = (
            sum(p[0] for p in pts) / len(pts),
            sum(p[1] for p in pts) / len(pts),
            sum(p[2] for p in pts) / len(pts),
        )
        return _contrast_ratio(fg_rgb, avg_bg)
    except Exception:
        return None


# ---- 浏览器端 DOM 巡检脚本（V-02 ~ V-06） -----------------------------------

_DOM_AUDIT_JS = r"""
(route) => {
  const findings = [];
  const vw = window.innerWidth;
  const vh = window.innerHeight;

  function cssPath(el) {
    if (!el || !el.tagName) return '';
    if (el.id) return '#' + el.id;
    const cls = (typeof el.className === 'string' ? el.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
    return el.tagName.toLowerCase() + (cls ? '.' + cls : '');
  }

  function isVisible(el) {
    if (!el || el.hidden) return false;
    const det = el.closest('details');
    if (det && !det.open && !el.closest('summary')) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    if (!(r.width > 0.5 && r.height > 0.5)) return false;
    const cx = r.left + r.width / 2;
    const cy = r.top + r.height / 2;
    let p = el.parentElement;
    while (p && p !== document.body && p !== document.documentElement) {
      const ps = getComputedStyle(p);
      if (/hidden|clip|auto|scroll/.test(ps.overflow + ' ' + ps.overflowX + ' ' + ps.overflowY)) {
        const pr = p.getBoundingClientRect();
        if (cx < pr.left || cx > pr.right || cy < pr.top || cy > pr.bottom) return false;
      }
      p = p.parentElement;
    }
    return true;
  }

  function parseRgba(str) {
    const m = String(str || '').match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([0-9.]+))?\)/);
    if (!m) return null;
    return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])];
  }

  function effectiveBg(el) {
    let cur = el;
    let hasGradientOrBlur = false;
    while (cur && cur.nodeType === 1) {
      const st = getComputedStyle(cur);
      if (st.backgroundImage && st.backgroundImage !== 'none') hasGradientOrBlur = true;
      if (st.backdropFilter && st.backdropFilter !== 'none') hasGradientOrBlur = true;
      const rgba = parseRgba(st.backgroundColor);
      if (rgba && rgba[3] >= 0.92) {
        return { rgb: [rgba[0], rgba[1], rgba[2]], uncertain: hasGradientOrBlur };
      }
      cur = cur.parentElement;
    }
    const bodyBg = parseRgba(getComputedStyle(document.body).backgroundColor) || [255, 255, 255, 1];
    return { rgb: [bodyBg[0], bodyBg[1], bodyBg[2]], uncertain: hasGradientOrBlur };
  }

  function lum(rgb) {
    const c = rgb.map(v => {
      const s = v / 255;
      return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }

  function contrast(a, b) {
    const l1 = lum(a), l2 = lum(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }

  // V-02: 横向溢出 + #book 1280x800 防折行
  const sw = document.documentElement.scrollWidth;
  if (sw > vw + 2) {
    findings.push({
      rule: 'V-02',
      severity: 'FAIL',
      message: `横向溢出: scrollWidth=${sw} > innerWidth=${vw}`,
      selector: 'html',
    });
  }
  if (String(route || '').startsWith('#book') && vw <= 1300) {
    const main = document.querySelector('#view-book .bk-main, #view-book .book-main, #view-book main');
    const side = document.querySelector('#view-book .bk-side, #view-book .book-side, #view-book aside');
    if (main && side && isVisible(main) && isVisible(side)) {
      const mr = main.getBoundingClientRect();
      const sr = side.getBoundingClientRect();
      if (Math.abs(mr.top - sr.top) >= 80) {
        findings.push({
          rule: 'V-02',
          severity: 'FAIL',
          message: `#book 窄屏右栏折行: main.top=${Math.round(mr.top)}, side.top=${Math.round(sr.top)}`,
          selector: cssPath(side),
          bbox: { x: sr.left, y: sr.top, width: sr.width, height: sr.height },
        });
      }
    }
  }

  // V-03: WCAG AA 文本对比度（抽样全页可见文本节点）
  const contrastCandidates = [];
  const textEls = document.querySelectorAll('h1,h2,h3,h4,p,a,button,label,span,td,th,li');
  for (const el of textEls) {
    if (!isVisible(el)) continue;
    const directText = Array.from(el.childNodes)
      .filter(n => n.nodeType === 3)
      .map(n => (n.textContent || '').trim())
      .join('');
    if (!directText || directText.length < 2) continue;
    const r = el.getBoundingClientRect();
    if (r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) continue;
    const st = getComputedStyle(el);
    const fg = parseRgba(st.color);
    if (!fg || fg[3] < 0.2) continue;
    const bgInfo = effectiveBg(el);
    const ratio = contrast([fg[0], fg[1], fg[2]], bgInfo.rgb);
    const fs = parseFloat(st.fontSize) || 14;
    const fw = parseInt(st.fontWeight, 10) || 400;
    const isLarge = fs >= 24 || (fs >= 18.66 && fw >= 700);
    const minRatio = isLarge ? 3.0 : 4.5;
    if (ratio < minRatio) {
      contrastCandidates.push({
        selector: cssPath(el),
        text: directText.slice(0, 32),
        ratio: Number(ratio.toFixed(2)),
        minRatio,
        fg: [fg[0], fg[1], fg[2]],
        uncertain: bgInfo.uncertain,
        bbox: { x: r.left, y: r.top, width: r.width, height: r.height },
      });
      if (contrastCandidates.length >= 25) break;
    }
  }

  // V-04: 可见交互元素热区尺寸与遮挡检查
  const interactives = document.querySelectorAll('button, a[href], [role="button"]');
  let v04Count = 0;
  for (const el of interactives) {
    if (!isVisible(el)) continue;
    const st = getComputedStyle(el);
    if (st.pointerEvents === 'none') continue;
    const r = el.getBoundingClientRect();
    if (r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) continue;
    if (r.width < 24 || r.height < 24) {
      findings.push({
        rule: 'V-04',
        severity: 'FAIL',
        message: `交互热区过小 (${Math.round(r.width)}x${Math.round(r.height)} < 24x24): ${(el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 24)}`,
        selector: cssPath(el),
        bbox: { x: r.left, y: r.top, width: r.width, height: r.height },
      });
      v04Count++;
    } else {
      const cx = Math.min(vw - 1, Math.max(0, r.left + r.width / 2));
      const cy = Math.min(vh - 1, Math.max(0, r.top + r.height / 2));
      const hit = document.elementFromPoint(cx, cy);
      if (hit && hit !== el && !el.contains(hit) && !hit.contains(el)) {
        findings.push({
          rule: 'V-04',
          severity: 'FAIL',
          message: `交互元素被遮挡 (${cssPath(hit)} 覆盖中心点)`,
          selector: cssPath(el),
          bbox: { x: r.left, y: r.top, width: r.width, height: r.height },
        });
        v04Count++;
      }
    }
    if (v04Count >= 20) break;
  }

  // V-05: 脏文本与占位符泄露（排除 code/pre/textarea/contenteditable）
  const dirtyPatterns = [
    /\bTraceback\b/,
    /\bKeyError\b/,
    /\bundefined\b/,
    /\[object Object\]/,
    /\{\{[a-zA-Z0-9_.-]+\}\}/,
    /&quot;|&amp;lt;/,
  ];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  let v05Count = 0;
  while ((node = walker.nextNode())) {
    const p = node.parentElement;
    if (!p || !isVisible(p)) continue;
    if (p.closest('pre, code, textarea, [contenteditable="true"], script, style')) continue;
    const txt = (node.textContent || '').trim();
    if (!txt) continue;
    for (const pat of dirtyPatterns) {
      if (pat.test(txt)) {
        const r = p.getBoundingClientRect();
        findings.push({
          rule: 'V-05',
          severity: 'FAIL',
          message: `脏文本/占位符泄露 (${pat.source}): ${txt.slice(0, 48)}`,
          selector: cssPath(p),
          bbox: { x: r.left, y: r.top, width: r.width, height: r.height },
        });
        v05Count++;
        break;
      }
    }
    if (v05Count >= 15) break;
  }

  // V-06 (Soft WARN): 卡片嵌套 > 3 层 + 导航/工具栏裸 Emoji
  const cards = document.querySelectorAll('.card, [class*="-card"]');
  for (const c of cards) {
    if (!isVisible(c)) continue;
    let depth = 0;
    let cur = c.parentElement;
    while (cur) {
      if (cur.matches && cur.matches('.card, [class*="-card"]')) depth++;
      cur = cur.parentElement;
    }
    if (depth >= 3) {
      const r = c.getBoundingClientRect();
      findings.push({
        rule: 'V-06',
        severity: 'WARN',
        message: `卡片嵌套深度 ${depth + 1} > 3`,
        selector: cssPath(c),
        bbox: { x: r.left, y: r.top, width: r.width, height: r.height },
      });
      break;
    }
  }
  const emojiRe = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{262F}\u{2631}-\u{26FF}]/u;
  const navBtns = document.querySelectorAll('nav button, nav a, header button, .toolbar button');
  let v06Emoji = 0;
  for (const nb of navBtns) {
    if (!isVisible(nb)) continue;
    const t = (nb.textContent || '').trim();
    if (emojiRe.test(t)) {
      const r = nb.getBoundingClientRect();
      findings.push({
        rule: 'V-06',
        severity: 'WARN',
        message: `导航/工具栏按钮疑似使用裸 Emoji 替代图标: ${t.slice(0, 24)}`,
        selector: cssPath(nb),
        bbox: { x: r.left, y: r.top, width: r.width, height: r.height },
      });
      v06Emoji++;
      if (v06Emoji >= 10) break;
    }
  }

  return { findings, contrastCandidates };
}
"""


def _annotate_screenshot(png_bytes: bytes, findings: list[Finding], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    draw = ImageDraw.Draw(img)
    for f in findings:
        if not f.bbox:
            continue
        x = int(f.bbox.get("x", 0))
        y = int(f.bbox.get("y", 0))
        w = max(4, int(f.bbox.get("width", 4)))
        h = max(4, int(f.bbox.get("height", 4)))
        color = (220, 38, 38) if f.severity == "FAIL" else (217, 119, 6)
        draw.rectangle([x, y, x + w, y + h], outline=color, width=3)
    img.save(dest)


def audit_page(
    page: Any,
    *,
    base_url: str,
    route: str,
    viewport_name: str,
    theme: str,
    allowlist: AllowlistState,
    report_dir: Path,
) -> dict[str, Any]:
    """对单个 (route, viewport, theme) 执行 V-01 ~ V-06 审计并按需输出标注截图。"""
    ext_requests: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []

    def _on_route(pw_route: Any) -> None:
        url = pw_route.request.url
        if _is_local_request(url):
            pw_route.continue_()
        else:
            ext_requests.append(url)
            pw_route.abort()

    def _on_console(msg: Any) -> None:
        if msg.type == "error":
            console_errors.append(msg.text)

    def _on_pageerror(err: Any) -> None:
        page_errors.append(str(err))

    page.route("**/*", _on_route)
    page.on("console", _on_console)
    page.on("pageerror", _on_pageerror)

    try:
        vp = VIEWPORTS[viewport_name]
        page.set_viewport_size(vp)
        page.goto(f"{base_url}/{route}", wait_until="domcontentloaded", timeout=15000)
        page.evaluate(
            "(t) => { localStorage.setItem('musespiral-theme', t); document.documentElement.setAttribute('data-theme', t); }",
            theme,
        )
        page.wait_for_timeout(450)

        eval_res = page.evaluate(_DOM_AUDIT_JS, route)
        findings: list[Finding] = []

        # V-01: 零外联与零报错
        for url in ext_requests:
            findings.append(Finding("V-01", "FAIL", f"检测到外域请求: {url}"))
        for ce in console_errors:
            findings.append(Finding("V-01", "FAIL", f"console.error: {ce[:160]}"))
        for pe in page_errors:
            findings.append(Finding("V-01", "FAIL", f"pageerror: {pe[:160]}"))

        # V-02 / V-04 / V-05 / V-06
        for raw_f in eval_res.get("findings") or []:
            f = Finding(
                rule=raw_f["rule"],
                severity=raw_f["severity"],
                message=raw_f["message"],
                selector=raw_f.get("selector", ""),
                bbox=raw_f.get("bbox"),
            )
            if f.severity == "FAIL" and _is_allowlisted(f.rule, f.selector, allowlist):
                continue
            findings.append(f)

        # V-03: 对比度（对渐变/毛玻璃候选做截图采样回退）
        contrast_cands = eval_res.get("contrastCandidates") or []
        png_bytes: bytes | None = None
        if contrast_cands or findings:
            png_bytes = page.screenshot(full_page=False)

        for cand in contrast_cands:
            if _is_allowlisted("V-03", cand["selector"], allowlist):
                continue
            ratio = cand["ratio"]
            if cand.get("uncertain") and png_bytes is not None:
                sampled = _pixel_fallback_contrast(png_bytes, cand["bbox"], tuple(cand["fg"]))
                if sampled is not None and sampled >= cand["minRatio"]:
                    continue
                if sampled is not None:
                    ratio = round(sampled, 2)
            findings.append(
                Finding(
                    rule="V-03",
                    severity="FAIL",
                    message=f"对比度不足 {ratio}:1 < {cand['minRatio']}:1 («{cand['text']}»)",
                    selector=cand["selector"],
                    bbox=cand["bbox"],
                )
            )

        annotated_rel: str | None = None
        if findings:
            if png_bytes is None:
                png_bytes = page.screenshot(full_page=False)
            safe_route = re.sub(r"[^a-zA-Z0-9_-]+", "_", route.lstrip("#") or "root")
            dest = report_dir / "annotated" / f"{safe_route}_{viewport_name}_{theme}.png"
            _annotate_screenshot(png_bytes, findings, dest)
            annotated_rel = str(dest)

        return {
            "route": route,
            "viewport": viewport_name,
            "theme": theme,
            "fail_count": sum(1 for f in findings if f.severity == "FAIL"),
            "warn_count": sum(1 for f in findings if f.severity == "WARN"),
            "findings": [f.to_dict() for f in findings],
            "annotated_screenshot": annotated_rel,
        }
    finally:
        page.unroute("**/*", _on_route)
        page.remove_listener("console", _on_console)
        page.remove_listener("pageerror", _on_pageerror)
