"""统一 chat 入口（Phase B 自 musespiral/ai.py 拆分）——网络调用 + 流式解析。

Uses any OpenAI-compatible chat completions endpoint (OpenAI / 通义 / 豆包 /
本地 /v1 兼容端点). 档案与路由取自 profiles.load_ai_config。

统一走 stream:true + SSE 逐块拼接（monk.party 实测仅支持流式）。

Hard rule: this module only produces text for human review. It never
publishes. 失败抛 AIError。
"""
from __future__ import annotations

from contextvars import ContextVar
import json
import threading
import time
from typing import Any

from .profiles import AIError, load_ai_config, load_profile


class AICancelledError(AIError):
    """流式 AI 请求被协作式取消。"""


def _close_resp(resp: Any) -> None:
    if hasattr(resp, "close"):
        try:
            resp.close()
        except Exception:
            pass


def _empty_ai_error(saw_reasoning: bool, finish_reason: str | None) -> AIError:
    if saw_reasoning:
        reason = finish_reason or "unknown"
        return AIError(
            f"模型仅返回了推理过程（reasoning）但正文为空（finish={reason}），"
            "建议在设置中切换非推理模型或调大输出上限"
        )
    return AIError("AI 响应为空（未收到内容）")

_LAST_USAGE: ContextVar[dict[str, int] | None] = ContextVar("_ms_last_ai_usage", default=None)


def clear_last_usage() -> None:
    """清空本上下文最近一次真实调用的 token 用量快照。"""
    _LAST_USAGE.set(None)


def pop_last_usage() -> dict[str, int] | None:
    """取出并清空本上下文最近一次真实调用捕获到的 token 用量。"""
    val = _LAST_USAGE.get()
    _LAST_USAGE.set(None)
    return dict(val) if isinstance(val, dict) else None


def _extract_usage(obj: Any) -> dict[str, int] | None:
    """从 SSE chunk 或 JSON 响应的 ``usage`` 字段提取非负整数 token 计数。"""
    if not isinstance(obj, dict):
        return None
    usage = obj.get("usage")
    if not isinstance(usage, dict):
        return None
    tokens_in = usage.get("prompt_tokens")
    tokens_out = usage.get("completion_tokens")
    if tokens_in is None and tokens_out is None:
        return None
    out: dict[str, int] = {
        "tokens_in": max(0, int(tokens_in or 0)),
        "tokens_out": max(0, int(tokens_out or 0)),
    }
    comp_det = usage.get("completion_tokens_details")
    r_tok = (comp_det.get("reasoning_tokens") if isinstance(comp_det, dict) else None)
    if r_tok is None:
        r_tok = usage.get("reasoning_tokens")
    if r_tok is not None:
        out["tokens_reasoning"] = max(0, int(r_tok or 0))
    prompt_det = usage.get("prompt_tokens_details")
    c_tok = (prompt_det.get("cached_tokens") if isinstance(prompt_det, dict) else None)
    if c_tok is None:
        c_tok = usage.get("cached_tokens")
    if c_tok is not None:
        out["tokens_cached"] = max(0, int(c_tok or 0))
    return out


# ---- 统一 chat 入口（四消费方收敛点，消灭各自 URL 拼接） ------------------


def _post_chat_stream(url: str, headers: dict, body: bytes, timeout: int):
    """发起流式 POST 并返回可迭代的响应行（SSE 字节行）——测试 mock 的接缝点。"""
    import urllib.request
    import urllib.error
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise AIError(f"AI 返回 {e.code}: {detail}") from e
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise AIError(f"调用 AI 失败: {e}") from e


def _sse_lines(text: str) -> list[bytes]:
    """把完整文本编码为 SSE 流块（测试助手：模拟 LLM 一次输出整段）。"""
    return [
        f'data: {{"choices":[{{"delta":{{"content":"{text}"}}}}]}}\n'.encode(),
        b"data: [DONE]\n",
    ]



def adapt_mock(resp_or_fn, url="", headers=None, body=b"{}", timeout=120):
    """测试适配：接受旧 requests-mock 函数或响应对象，转为 BytesIO。
    chat() 的双格式解析（JSON 分支）直接可用。"""
    import io
    if callable(resp_or_fn):
        try:
            resp = resp_or_fn(url, headers=headers or {}, json=json.loads(body) if body else {}, timeout=timeout)
        except AIError:
            raise
        except Exception as e:
            raise AIError(f"调用 AI 失败: {e}") from e
    else:
        resp = resp_or_fn
    return io.BytesIO(json.dumps(resp.json()).encode())


def _chat_request(
    messages: list[dict[str, str]],
    *,
    task: str | None,
    temperature: float,
    profile: str | None,
    model: str | None = None,
    include_usage: bool = True,
) -> tuple[str, dict[str, str], bytes]:
    """chat/chat_stream 共用请求前置：档案路由 + 头 + URL + 请求体字节。

    抽出为单一拼装点（F25 收敛语义不变——两入口消费同一前置，绝不各拼 URL）。
    `model` 显式给出时覆盖档案 model（N-3 源级 AI 配置的 model 键）——
    base_url/api_key 仍取档案，只换模型名。
    """
    cfg = load_profile(profile) if profile else load_ai_config(task)
    effective_model = model or cfg.get("model")
    if not (cfg.get("base_url") and effective_model):
        raise AIError("AI 未配置（base_url/model 缺失）。请先运行: musespiral ai config --profile <名> --base-url <URL> --api-key <KEY> --model <MODEL>")
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    req_obj: dict[str, Any] = {
        "model": effective_model, "messages": messages,
        "temperature": temperature, "stream": True,
    }
    if include_usage:
        req_obj["stream_options"] = {"include_usage": True}
    body = json.dumps(req_obj).encode("utf-8")
    return url, headers, body


def _post_with_usage_fallback(
    messages: list[dict[str, str]],
    *,
    task: str | None,
    temperature: float,
    timeout: int,
    profile: str | None,
    model: str | None,
):
    """优先携带 stream_options.include_usage 请求；若端点 400 拒收该字段则自动降级重发。"""
    url, headers, body = _chat_request(
        messages, task=task, temperature=temperature, profile=profile, model=model, include_usage=True)
    try:
        return _post_chat_stream(url, headers, body, timeout)
    except AIError as exc:
        msg = str(exc)
        if "400" in msg and "stream_options" in msg:
            url, headers, body = _chat_request(
                messages, task=task, temperature=temperature, profile=profile, model=model, include_usage=False)
            return _post_chat_stream(url, headers, body, timeout)
        raise


def chat(
    messages: list[dict[str, str]],
    *,
    task: str | None = None,
    temperature: float = 0.6,
    timeout: int = 120,
    profile: str | None = None,
    model: str | None = None,
) -> str:
    """按任务路由取档案并调用 chat completions（流式），返回拼接后正文。

    统一走 stream:true + SSE 逐块拼接（monk.party 实测仅支持流式）。
    api_key 为空时不带 Authorization 头（本地 Ollama）。失败抛 AIError。
    profile 显式指定档案名时覆盖路由（F45 ai check --profile 用；与 task
    同时给时 profile 优先），档案不存在视同未配置走通用报错。
    model 给出时覆盖档案 model（N-3 源级 AI 配置读侧覆盖用）。
    """
    resp = _post_with_usage_fallback(
        messages, task=task, temperature=temperature, timeout=timeout, profile=profile, model=model)
    clear_last_usage()

    # 双格式解析（最大兼容）：先看首行是否 SSE 流式（data: ...），是则逐块
    # 拼接 delta.content；否则当普通 JSON 响应解析 message.content——旧测试
    # mock（返回 .json() 对象）与纯流式端点均直接可用
    raw = resp.read() if hasattr(resp, "read") else b"".join(resp)
    text = raw.decode("utf-8", "replace").strip()

    saw_reasoning = False
    finish_reason: str | None = None

    if any(_l.startswith("data: ") for _l in text.splitlines()):
        # SSE 流式（首行允许前导 SSE 注释行——": keepalive" 等网关心跳，
        # magpie/monk.party 等本地网关在上游慢启动时先发注释行再发数据）
        parts: list[str] = []
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("data: "):
                continue
            payload = line[len("data: "):]
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
                u = _extract_usage(chunk)
                if u is not None:
                    _LAST_USAGE.set(u)
                    if u.get("tokens_reasoning", 0) > 0:
                        saw_reasoning = True
                choices = chunk.get("choices")
                if isinstance(choices, list) and choices:
                    fr = choices[0].get("finish_reason")
                    if isinstance(fr, str) and fr:
                        finish_reason = fr
                    delta = choices[0].get("delta", {})
                    if isinstance(delta, dict):
                        if delta.get("reasoning_content"):
                            saw_reasoning = True
                        parts.append(delta.get("content", "") or "")
            except (json.JSONDecodeError, IndexError, KeyError, AttributeError):
                continue  # 跳过坏块，不中断整体
        result = "".join(parts).strip()
    else:
        # 普通 JSON（非流式 / 旧 mock）
        try:
            data = json.loads(text)
            u = _extract_usage(data)
            if u is not None:
                _LAST_USAGE.set(u)
                if u.get("tokens_reasoning", 0) > 0:
                    saw_reasoning = True
            c0 = data["choices"][0]
            fr = c0.get("finish_reason")
            if isinstance(fr, str) and fr:
                finish_reason = fr
            msg_obj = c0["message"]
            if isinstance(msg_obj, dict) and msg_obj.get("reasoning_content"):
                saw_reasoning = True
            result = (msg_obj["content"] or "").strip()
        except (json.JSONDecodeError, KeyError, IndexError, ValueError, TypeError) as e:
            raise AIError(f"AI 响应格式异常: {e}") from e

    if not result:
        raise _empty_ai_error(saw_reasoning, finish_reason)
    return result


def chat_stream(
    messages: list[dict[str, str]],
    *,
    task: str | None = None,
    temperature: float = 0.6,
    timeout: int = 120,
    profile: str | None = None,
    model: str | None = None,
    on_delta=None,
    cancel_event: threading.Event | None = None,
    max_wall_sec: float | None = 300.0,
) -> str:
    """chat() 的增量形态（E-4 流式骨架批，2026-11-19）：SSE delta 到达即回调
    ``on_delta(片段)``，最终仍返回拼接全文。

    v1.1.x 护栏（G-02 / G-03）：支持协作式取消 ``cancel_event`` 与总耗时护栏
    ``max_wall_sec``（默认 300s），每读取一行 SSE（含 reasoning/keepalive 行）
    即刻检查并在触发时关闭底层响应流；若仅收到 reasoning_content 而正文为空，
    抛出明确可操作中文错误。
    """
    if cancel_event is not None and cancel_event.is_set():
        raise AICancelledError("AI 流式生成已取消")
    resp = _post_with_usage_fallback(
        messages, task=task, temperature=temperature, timeout=timeout, profile=profile, model=model)
    clear_last_usage()

    started = time.monotonic()
    parts: list[str] = []
    raw_lines: list[bytes] = []
    saw_sse = False
    saw_reasoning = False
    finish_reason: str | None = None
    for raw in resp:  # 逐行惰性迭代——真流式的关键（BytesIO mock 同样可迭代）
        if cancel_event is not None and cancel_event.is_set():
            _close_resp(resp)
            raise AICancelledError("AI 流式生成已取消")
        if max_wall_sec is not None and (time.monotonic() - started) > max_wall_sec:
            _close_resp(resp)
            raise AIError(f"AI 流式生成超过总时长上限（{int(max_wall_sec)}s），已主动终止")
        raw_lines.append(raw)
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data: "):
            continue
        saw_sse = True
        payload = line[len("data: "):]
        if payload == "[DONE]":
            break
        delta = ""
        try:
            chunk = json.loads(payload)
            u = _extract_usage(chunk)
            if u is not None:
                _LAST_USAGE.set(u)
                if u.get("tokens_reasoning", 0) > 0:
                    saw_reasoning = True
            choices = chunk.get("choices")
            if isinstance(choices, list) and choices:
                fr = choices[0].get("finish_reason")
                if isinstance(fr, str) and fr:
                    finish_reason = fr
                d_obj = choices[0].get("delta", {})
                if isinstance(d_obj, dict):
                    if d_obj.get("reasoning_content"):
                        saw_reasoning = True
                    delta = d_obj.get("content", "") or ""
        except (json.JSONDecodeError, IndexError, KeyError, AttributeError):
            continue  # 跳过坏块，不中断整体
        if delta:
            parts.append(delta)
            if on_delta is not None:
                on_delta(delta)

    if saw_sse:
        result = "".join(parts).strip()
    else:
        # 普通 JSON（非流式 / 旧 mock）：无增量可回调
        text = b"".join(raw_lines).decode("utf-8", "replace").strip()
        try:
            data = json.loads(text)
            u = _extract_usage(data)
            if u is not None:
                _LAST_USAGE.set(u)
                if u.get("tokens_reasoning", 0) > 0:
                    saw_reasoning = True
            c0 = data["choices"][0]
            fr = c0.get("finish_reason")
            if isinstance(fr, str) and fr:
                finish_reason = fr
            msg_obj = c0["message"]
            if isinstance(msg_obj, dict) and msg_obj.get("reasoning_content"):
                saw_reasoning = True
            result = (msg_obj["content"] or "").strip()
        except (json.JSONDecodeError, KeyError, IndexError, ValueError, TypeError) as e:
            raise AIError(f"AI 响应格式异常: {e}") from e

    if not result:
        raise _empty_ai_error(saw_reasoning, finish_reason)
    return result
