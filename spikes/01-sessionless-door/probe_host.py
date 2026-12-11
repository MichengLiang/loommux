"""E3、E4：真的 Claude Code 连进来时，服务器在请求那一刻认得出谁，钩子说了什么，杀掉它以后各方看到什么。

跑法（workbench 根）::

    uv run --package postcard-server python projects/loommux/spikes/01-sessionless-door/probe_host.py [情形 ...]

情形：mcp（调一次 MCP 工具）、bash（Bash 工具里 curl 探针）、subagent（派一个 subagent，由它调 MCP 工具）、kill9、term（卡在一个
60 秒的工具调用里时对 claude 发 SIGKILL / SIGTERM）。不写就全跑。每个情形的记录写进 evidence/<情形>.json：服务器在每个请求
进来时认出的进程与祖先链、MCP 请求的 _meta 与请求头、http 钩子的正文，与 command 钩子写下的事件（带 $PPID，每个事件一个文件）。
要 vidaimock 与原版 claude；Anthropic API 由 vidaimock 扮，不花额度。
"""

from __future__ import annotations

import json
import signal
import socket
import subprocess
import sys
import tempfile
import time
from functools import partial
from pathlib import Path

import anyio
import psutil
import uvicorn

sys.path.insert(0, str(Path(__file__).parent))
import harness  # noqa: E402

HERE = Path(__file__).parent
PROMPTS = {"mcp": harness.MCP_CALL, "bash": harness.BASH, "subagent": harness.SUBAGENT, "kill9": harness.LONG, "term": harness.LONG}


def _hook_files(host: harness.Host) -> set[Path]:
    return set(host.hook_log.glob("*.json"))


def _hooks(host: harness.Host, before: set[Path]) -> list[dict]:
    fresh = sorted(_hook_files(host) - before, key=lambda path: path.stat().st_mtime_ns)
    return [json.loads(path.read_text()) for path in fresh]


async def _scenario(name: str, host: harness.Host, url: str, seen: harness.Seen) -> dict:
    begin = len(seen.records)
    hooks_before = _hook_files(host)
    command = host.command(f"{PROMPTS[name]} go", url)
    result: dict = {"scenario": name}
    if name in ("kill9", "term"):
        async with await anyio.open_process(command, cwd=host.work) as process:
            result["claude_pid"] = process.pid
            with anyio.fail_after(60):
                await seen.until(lambda record: record["kind"] == "tool" and record.get("label") == "long", begin)
            killed_at = time.monotonic()
            process.send_signal(signal.SIGKILL if name == "kill9" else signal.SIGTERM)
            result["exit"] = await process.wait()
        await anyio.sleep(3)
        result["pid_exists_after"] = psutil.pid_exists(result["claude_pid"])
        cancelled = [record for record in seen.records[begin:] if record["kind"] == "tool-cancelled"]
        result["tool_cancelled_after_s"] = round(cancelled[0]["t"] - (killed_at - seen.started), 3) if cancelled else None
    else:
        with anyio.fail_after(150):
            done = await anyio.run_process(command, cwd=host.work, check=False)
        result["exit"], result["stdout"] = done.returncode, done.stdout.decode()[-300:]
        result["stderr"] = done.stderr.decode()[-1500:]
        await anyio.sleep(1.5)
    result["server"] = seen.records[begin:]
    result["command_hooks"] = _hooks(host, hooks_before)
    return result


async def main(names: list[str]) -> None:
    mock, real = harness.vidaimock(), harness.real_claude()
    if mock is None or real is None:
        raise SystemExit("needs vidaimock and the original claude on PATH")
    # 隔离的 Claude Code 配置、剧本与钩子文件只活这一次：要留的都已写进 evidence/。
    with tempfile.TemporaryDirectory(prefix="sessionless-door-") as temporary:
        await _run(Path(temporary), mock, real, names)


async def _run(root: Path, mock: str, real: Path, names: list[str]) -> None:
    # 先绑好、listen 好再交给 uvicorn：Claude Code 连得早也只是在 backlog 里排队，不必等 uvicorn 报“起来了”。
    listening = socket.create_server(("127.0.0.1", 0))
    probe_port, mock_port = listening.getsockname()[1], harness.free_port()
    harness.write_script(root / "mock", probe_port)
    seen = harness.Seen([], time.monotonic())
    server, app = harness.build(seen)
    web = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning"))
    evidence = HERE / "evidence"
    evidence.mkdir(exist_ok=True)
    mock_command = [
        mock,
        "--host",
        "127.0.0.1",
        "--port",
        str(mock_port),
        "--config-dir",
        str(root / "mock"),
        "--latency",
        str(harness.LATENCY_MS),
    ]
    async with await anyio.open_process(mock_command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as mock_process:
        await anyio.to_thread.run_sync(harness.wait_healthy, mock_port)
        host = harness.make_host(root, real, mock_port, probe_port)
        version = (await anyio.run_process([str(real), "--version"])).stdout.decode().strip()
        print("probe server", probe_port, "· claude", version)
        async with server.serving(), anyio.create_task_group() as group:
            group.start_soon(partial(web.serve, sockets=[listening]))
            for name in names:
                result = await _scenario(name, host, f"http://127.0.0.1:{probe_port}/mcp", seen)
                (evidence / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
                print(
                    name,
                    "exit",
                    result.get("exit"),
                    "· server records",
                    len(result["server"]),
                    "· command hooks",
                    len(result["command_hooks"]),
                )
            web.should_exit = True
        mock_process.terminate()


if __name__ == "__main__":
    anyio.run(main, sys.argv[1:] or list(PROMPTS))
