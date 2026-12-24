"""量一量：电脑休眠、待机时，WSL 的两只钟各怎样走；醒来以后，墙上的钟隔多久才对上。

只读两份日志，不碰钟，也不让电脑睡：WSL 的 journal 每一条都带着墙上与单调两只钟；Windows 的电源日志说几点进了哪种状态。
"""

import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

PWSH = "/mnt/c/Users/t103o/AppData/Local/Microsoft/WindowsApps/pwsh.exe"
EVIDENCE = Path(__file__).parent / "evidence"
# Kernel-Power 的事件：42 进入睡眠（TargetState 5 是休眠），107 恢复，506 与 507 进出低电量待机。
ASLEEP, RESUMED, STANDBY, STANDBY_OVER = 42, 107, 506, 507


class Entry(NamedTuple):
    """journal 的一条：哪一次开机，墙上的钟（Unix 秒），单调钟（秒）。"""

    boot: str
    wall: float
    ticks: float


class Event(NamedTuple):
    """电源日志的一条：编号，Windows 的钟（Unix 秒），进入睡眠时要进的状态。"""

    number: int
    wall: float
    state: str


def journal() -> list[Entry]:
    done = subprocess.run(
        ["journalctl", "-o", "json", "--output-fields=_BOOT_ID", "--no-pager"], capture_output=True, text=True, check=True
    )
    rows = [json.loads(line) for line in done.stdout.splitlines()]
    entries = [Entry(row["_BOOT_ID"][:6], int(row["__REALTIME_TIMESTAMP"]) / 1e6, int(row["__MONOTONIC_TIMESTAMP"]) / 1e6) for row in rows]
    boots = list(dict.fromkeys(entry.boot for entry in entries))
    return sorted(entries, key=lambda entry: (boots.index(entry.boot), entry.ticks))


def power(since: float) -> list[Event]:
    start = datetime.fromtimestamp(since).strftime("%Y-%m-%dT%H:%M:%S")
    script = f"""
    Get-WinEvent -FilterHashtable @{{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'; Id=42,107,506,507; StartTime='{start}'}} |
      Sort-Object TimeCreated | ForEach-Object {{
        $x = [xml]$_.ToXml(); $state = ($x.Event.EventData.Data | Where-Object Name -eq 'TargetState').'#text'
        '{{0}} {{1:o}} {{2}}' -f $_.Id, $_.TimeCreated, $state }}
    """
    done = subprocess.run([PWSH, "-NoProfile", "-Command", script], capture_output=True, text=True, check=True)
    rows = [line.split() for line in done.stdout.splitlines() if line.strip()]
    return [Event(int(row[0]), datetime.fromisoformat(row[1]).timestamp(), row[2] if len(row) > 2 else "") for row in rows]


def _at(wall: float) -> str:
    return f"{datetime.fromtimestamp(wall):%m-%d %H:%M:%S}"


def jumps(entries: list[Entry], events: list[Event]) -> list[str]:
    """墙上的钟比单调钟多走半秒以上的每一处；那时 Windows 在哪种状态；醒来以后至少还走了多久旧钟。"""

    lines = ["睡前最后一条 → 跳后第一条 · 跳了几秒 · Windows 进的状态 · 醒来以后至少还走了几秒旧钟（空着：照不出来）"]
    for before, after in zip(entries, entries[1:], strict=False):
        skipped = (after.wall - before.wall) - (after.ticks - before.ticks)
        if before.boot != after.boot or skipped < 0.5:
            continue
        inside = [event for event in events if before.wall - 60 <= event.wall <= after.wall]
        states = {"5": "休眠"}
        said = "、".join(dict.fromkeys(states.get(event.state, event.state) for event in inside if event.number == ASLEEP)) or "没有记录"
        # 恢复那一条是醒来第一刻写的，Windows 自己的钟那时也还停在睡前：WSL 有比它更晚、又在跳以前的，就是醒来以后盖的旧戳。
        resumed = [event.wall for event in inside if event.number == RESUMED]
        late = before.wall - resumed[-1] if resumed else 0.0
        lines.append(f"{_at(before.wall)} → {_at(after.wall)} · {skipped:.1f} · {said} · {f'{late:.1f}' if late > 0 else ''}")
    return lines


def standbys(entries: list[Entry], events: list[Event]) -> list[str]:
    """一分钟以上的低电量待机里，两只钟各走了多少。只看待机期间的 journal：第一条到最后一条。"""

    lines = ["待机 · WSL 其间写了几条 · 头尾两条之间墙上走了几秒 · 单调走了几秒 · 差"]
    began: float | None = None
    for event in events:
        if event.number == STANDBY:
            began = event.wall
        elif event.number == STANDBY_OVER and began is not None:
            inside = [entry for entry in entries if began <= entry.wall <= event.wall]
            if event.wall - began > 60 and len(inside) > 1 and inside[0].boot == inside[-1].boot:
                wall, ticks = inside[-1].wall - inside[0].wall, inside[-1].ticks - inside[0].ticks
                lines.append(f"{_at(began)} → {_at(event.wall)} · {len(inside)} · {wall:.1f} · {ticks:.1f} · {wall - ticks:.1f}")
            began = None
    return lines


def main() -> None:
    entries = journal()
    events = power(entries[0].wall)
    for name, lines in (("jumps", jumps(entries, events)), ("standbys", standbys(entries, events))):
        (EVIDENCE / f"{name}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"## {name}", *lines, sep="\n")


if __name__ == "__main__":
    main()
