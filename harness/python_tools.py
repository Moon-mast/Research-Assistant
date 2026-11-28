"""受确认门控的 Python 执行工具：让 agent 能跑一次性脚本（数据处理、zlib 解压、格式转换等）。

- 任意代码都能干 PDF/OCR 之外的事，是"环境能力"的兜底：模型可先 write_file 落一个
  脚本再执行，或直接 python_exec 一段短代码。
- 安全模型：与 write_file 相同的 confirm 流程——执行前必须经用户确认（GUI 弹确认条 /
  CLI y/n）；脚本在独立子进程中执行，超时后终止并回收该进程。
- 独立命名空间不会保留执行状态；它不是文件系统或网络沙箱。
"""
from __future__ import annotations

import io
import contextlib
import multiprocessing

from .tools import Tool, make_tool

MAX_OUTPUT_CHARS = 8000
PYTHON_TIMEOUT = 120.0


def _run_python(code: str) -> str:
    """在可终止的子进程执行代码；超时抛错，让工具层报告失败。"""
    code = (code or "").strip()
    if not code:
        raise ValueError("code 为空")
    if len(code) > 20_000:
        raise ValueError("代码过长（>2 万字符），请精简或分段执行")

    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_python_worker, args=(code, sender), daemon=True)
    try:
        process.start()
        sender.close()
        if not receiver.poll(PYTHON_TIMEOUT):
            raise TimeoutError(f"Python 脚本执行超过 {PYTHON_TIMEOUT:g}s，已终止脚本进程。")
        try:
            return receiver.recv()
        except EOFError:
            raise RuntimeError("Python 脚本进程异常退出，未返回结果。") from None
    finally:
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join()
            process.close()
        receiver.close()
        sender.close()


def _python_worker(code: str, sender) -> None:
    try:
        sender.send(_execute_python(code))
    except BaseException as exc:
        sender.send(f"[执行出错] {type(exc).__name__}: {exc}")
    finally:
        sender.close()


def _execute_python(code: str) -> str:
    """仅在子进程内执行；不影响宿主的 stdout/stderr。"""
    buf = io.StringIO()
    env = {"__name__": "__exec__", "__builtins__": __builtins__}
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            exec(compile(code, "<python_exec>", "exec"), env, env)  # noqa: S102 —— 受确认门控的设计能力
    except Exception as e:
        out = buf.getvalue()
        err = f"{type(e).__name__}: {e}"
        head = (out[: MAX_OUTPUT_CHARS // 2] + ("\n…[输出截断]" if len(out) > MAX_OUTPUT_CHARS // 2 else "")) if out else ""
        return f"[执行出错] {err}" + (f"\n-- 出错前的输出 --\n{head}" if head else "")
    out = buf.getvalue().rstrip("\n")
    if len(out) > MAX_OUTPUT_CHARS:
        out = out[:MAX_OUTPUT_CHARS] + f"\n…[输出截断，共 {len(out)} 字符]"
    return out if out else "（无输出——如需看到结果请用 print()）"


def build_python_tools() -> list[Tool]:
    """生成 python_exec 工具（子进程执行，受确认门控）。"""
    return [
        make_tool(
            _run_python,
            name="python_exec",
            description=(
                "执行一段 Python 脚本并返回 print 输出（用于数据处理、格式转换、解压、"
                "批量重命名、调用已安装的第三方库等）。代码在用户确认后运行；"
                "只回传 stdout，需要看到什么就 print 什么。"
            ),
            confirm=True,
            # 外层留出启动/回收进程的余量，脚本自身由 PYTHON_TIMEOUT 限制。
            timeout=PYTHON_TIMEOUT + 10.0,
        ),
    ]
