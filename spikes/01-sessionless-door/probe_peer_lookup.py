"""E2：凭对端端口认出本机上连进来的进程，它死了多久看得出；事后轮询抓不抓得到一次性的客户端；一个在跑的守护者此刻被谁连着。

跑法（workbench 根）::

    uv run python projects/loommux/spikes/01-sessionless-door/probe_peer_lookup.py [--daemon-port 8811] [--rounds 20]

不改任何东西：自己起一个监听与一个客户端子进程量第一件；对守护者只读进程表与连接表。结果写进 evidence/peer_lookup.json。
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).parent))
from harness import ancestry, process_of  # noqa: E402

HERE = Path(__file__).parent


def lookup_and_death() -> dict:
    """起一个监听，让子进程连上来；从服务端这一侧凭对端端口反查进程，再杀掉它看进程表。"""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        client = subprocess.Popen(
            [sys.executable, "-c", f"import socket,time; s=socket.create_connection(('127.0.0.1',{port})); time.sleep(30)"]
        )
        connection, peer = server.accept()
        started = time.perf_counter()
        pid = process_of(peer[1], port)
        took_ms = (time.perf_counter() - started) * 1000
        client.kill()
        client.wait()
        connection.close()
        return {
            "peer": list(peer),
            "found_pid": pid,
            "client_pid": client.pid,
            "lookup_ms": round(took_ms, 2),
            "connections_scanned": len(psutil.net_connections(kind="tcp")),
            "exists_after_kill": psutil.pid_exists(client.pid),
        }


def polling_misses_one_shot(daemon_port: int, loommux: Path) -> dict:
    """每 20 ms 采一次连到守护者的连接，同时跑一个一次性的命令行请求：看采样里有没有它。抓不抓得到看运气，所以由 main 跑多轮。"""
    seen: dict[int, str] = {}
    stop = threading.Event()

    def sample() -> None:
        while not stop.is_set():
            for connection in psutil.net_connections(kind="tcp"):
                if connection.raddr and connection.raddr.port == daemon_port and connection.pid:
                    try:
                        seen.setdefault(connection.pid, psutil.Process(connection.pid).name())
                    except psutil.Error:
                        seen.setdefault(connection.pid, "?")
            time.sleep(0.02)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    time.sleep(0.3)
    one_shot = subprocess.Popen(
        [str(loommux), "--url", f"http://127.0.0.1:{daemon_port}", "board", "snapshot"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    one_shot.wait()
    time.sleep(0.3)
    stop.set()
    sampler.join()
    return {"one_shot_pid": one_shot.pid, "one_shot_exit": one_shot.returncode, "sampled": seen, "caught": one_shot.pid in seen}


def snapshot(daemon_port: int) -> list[dict]:
    """此刻连着守护者的每个进程与它的祖先链。"""
    rows = []
    for connection in psutil.net_connections(kind="tcp"):
        if connection.raddr and connection.raddr.port == daemon_port and connection.status == "ESTABLISHED" and connection.pid:
            # psutil 的 laddr 在没有地址时是空元组，类型上两种都写着；连着守护者的这一头一定有地址。
            local = connection.laddr
            rows.append({"local_port": local.port if local else None, "pid": connection.pid, "chain": ancestry(connection.pid)})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--daemon-port", type=int, default=8811)
    parser.add_argument("--rounds", type=int, default=20, help="一次性请求跑几轮，看轮询抓到几次")
    args = parser.parse_args()
    loommux = Path(sys.executable).with_name("loommux")
    rounds = [polling_misses_one_shot(args.daemon_port, loommux) for _ in range(args.rounds)]
    result = {
        "lookup_and_death": lookup_and_death(),
        "polling": {"rounds": len(rounds), "caught": sum(r["caught"] for r in rounds), "first": rounds[0]},
        "snapshot": snapshot(args.daemon_port),
    }
    (HERE / "evidence").mkdir(exist_ok=True)
    (HERE / "evidence" / "peer_lookup.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "snapshot"}, ensure_ascii=False))
    for row in result["snapshot"]:
        print(row["local_port"], " ← ".join(f"{c.get('pid')}:{c.get('name')}" for c in row["chain"][:5]))


if __name__ == "__main__":
    main()
