"""Studio 工作台命令：studio。

R1 自 cli.py 拆分（正典 §四）；函数体逐字节保留，仅 @cli→@click 装饰器与
函数内相对导入层级（from . → from ..）两类机械调整。

Wave E E-S2（2026-12-10，正典=《musespiral-WaveE-移动端传书与碎片捕获-详细
设计-2026-12-10》§3.1 L4 / §二 D-2）：新增 `--lan-drop <HOST:PORT>` 显式 opt-in
局域网窄门（默认关闭）。启用时并发拉起独立 `ThreadingHTTPServer` 守护线程，
终端输出一次性配对地址 + 5 分钟有效配对码（有 `segno`/`qrcode` 任一可选库时
另附 ASCII 二维码）。主 Studio 仍只绑 `127.0.0.1:8766`，绑定与免密体验零改动。
"""
from __future__ import annotations

import importlib
import threading
from pathlib import Path

import click


def _parse_lan_drop(spec: str) -> tuple[str, int]:
    """`<HOST:PORT>` → (host, port)；非法即 click 可读错误。"""
    host, _, port_s = spec.rpartition(":")
    if not host or not port_s.isdigit() or not (0 < int(port_s) < 65536):
        raise click.BadParameter("--lan-drop 需形如 <HOST:PORT>，如 0.0.0.0:8767")
    return host, int(port_s)


def _pair_url(host: str, port: int, code: str) -> str:
    """配对地址：显式 host 原样；`0.0.0.0`/`::` 留占位提示用户换成 LAN/Tailscale IP。

    零网络：不做任何 socket 探测，只按用户给定 host 拼 URL。
    """
    shown = host if host not in ("0.0.0.0", "::", "") else "<本机 LAN/Tailscale IP>"
    return f"http://{shown}:{port}/m#pair={code}"


def _qr_matrix(text: str) -> list[list[bool]] | None:
    """可选二维码库（`segno`/`qrcode`，经 importlib 以免静态依赖）→ 位矩阵。"""
    for name in ("segno", "qrcode"):
        try:
            lib = importlib.import_module(name)
        except ImportError:
            continue
        if name == "segno":
            return [[bool(bit) for bit in row] for row in lib.make(text, error="m").matrix]
        obj = lib.QRCode(border=2)
        obj.add_data(text)
        obj.make(fit=True)
        return [list(row) for row in obj.get_matrix()]
    return None


def _ascii_qr(text: str) -> str | None:
    """ASCII 二维码（无可选库 → None；绝不伪造不可扫描的假码）。"""
    try:
        matrix = _qr_matrix(text)
    except Exception:  # 库内部异常不拖垮启动
        return None
    if not matrix:
        return None
    return "\n".join("".join("██" if cell else "  " for cell in row) for row in matrix)


# ── studio ────────────────────────────────────────────────
@click.command()
@click.option(
    "--root", required=True, type=click.Path(exists=True, file_okay=False),
    help="工作目录（文章/产物/发布日志的边界）",
)
@click.option("--port", default=8766, type=int, help="工作台端口（仅绑定 127.0.0.1）")
@click.option("--db", "db_path", default=None, type=click.Path(), help="预留数据库路径（透传 studio.make_server）")
@click.option("--no-open", is_flag=True, help="不自动打开浏览器（launchd 常驻场景用，见 deploy/ 模板）")
@click.option(
    "--lan-drop", "lan_drop", default=None,
    help="显式开启局域网捕获窄门 <HOST:PORT>（如 0.0.0.0:8767 或 <tailscale-ip>:8767）；默认关闭",
)
def studio(root: str, port: int, db_path: str | None, no_open: bool, lan_drop: str | None) -> None:
    """启动 Studio 本地工作台（队列/详情/仪表盘三视图，仅回环地址）。

    `--lan-drop` 额外并发拉起捕获窄门：仅挂载移动端静态面与 6 条 `/api/capture/*`
    数据面（强制 Bearer + CORS 白名单 + 限流，其余路径 404），主站绑定与免密
    体验零改动。
    """
    import webbrowser

    from ..infra import capture_auth
    from ..studio import make_lan_drop_server, make_server
    from ..studio.security import _StudioContext

    lan_spec = _parse_lan_drop(lan_drop) if lan_drop else None  # 先校验，别起了主站才报错
    with make_server(root, port=port, db=db_path) as httpd:
        actual_port = httpd.server_address[1]  # --port 0 时取系统分配的实际端口
        url = f"http://127.0.0.1:{actual_port}"
        click.echo(f"Studio 工作台已启动: {url}")
        click.echo(f"   工作目录: {Path(root).resolve()}")
        lan = None
        if lan_spec is not None:
            host, lan_port = lan_spec
            capture_auth.ensure_token()  # 令牌缺则生成（0600 落盘；只在掩码面回显）
            code = capture_auth.new_pair_code()
            ctx = _StudioContext(root=Path(root).expanduser().resolve(), db=db_path)
            lan = make_lan_drop_server(ctx, host, lan_port)
            threading.Thread(target=lan.serve_forever, daemon=True).start()
            target = _pair_url(host, lan_port, code)
            click.echo(f"捕获窄门已启动（LAN）: http://{host}:{lan_port}/m")
            click.echo(f"   配对码（5 分钟有效，单次使用）: {code}")
            click.echo(f"   手机扫码地址: {target}")
            qr = _ascii_qr(target)
            if qr:
                click.echo(qr)
        click.echo("按 Ctrl+C 停止")
        if not no_open:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            click.echo("\n已停止 Studio")
        finally:
            if lan is not None:
                lan.shutdown()
                lan.server_close()
