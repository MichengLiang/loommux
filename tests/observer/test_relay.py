"""等着的事动了，往外说一层：等它的那一格、那个监视也算动了（:ref:`动静往外说一层`）。

前几条直接喂 ``relayed`` 与 ``telling``；后两条起真实的守护者与几台 kernel，一台等着一台。

证明的规格：:ref:`动静`。
"""

import math
import sys
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from gates import GateFactory
from hypermorph import ObjectHandle
from keepers import DaemonFactory

import loommux
from loommux.contract import logs
from loommux.contract.names import KERNEL_VARIABLE
from loommux.contract.sideband import ACTIVITY_MIME
from loommux.observer import relay

# 里面那一格：门开以前一直在打印。打印得快慢不影响结论，测试只等“又动了一次”。
TICKS = """import os, time
while not os.path.exists({gate!r}):
    print("tick", flush=True)
    time.sleep(0.05)"""


async def test_a_burst_is_said_at_once_and_its_last_movement_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    # 间隔设成没有尽头：第一声当场说，其余的欠着，等完的那一刻补一声。几千次动静，两声。
    monkeypatch.setattr(relay, "INTERVAL", math.inf)
    said: list[int] = []
    heard_at_once: list[int] = []

    async def wait(moved: Any) -> str:
        moved()
        heard_at_once.append(len(said))
        for _ in range(5000):
            moved()
        return "done"

    assert await relay.relayed(wait, lambda: said.append(1)) == "done"
    assert heard_at_once == [1] and len(said) == 2


async def test_a_movement_held_back_is_said_while_the_wait_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(relay, "INTERVAL", 0.01)
    said: list[int] = []
    twice = anyio.Event()

    def say() -> None:
        said.append(1)
        if len(said) == 2:
            twice.set()

    async def wait(moved: Any) -> None:
        moved()
        moved()
        # 没有新的动静来推它：欠着的那一声自己到点说。
        await twice.wait()

    with anyio.fail_after(10):
        await relay.relayed(wait, say)


async def test_nothing_moving_says_nothing_and_a_failure_comes_back_as_it_is() -> None:
    said: list[int] = []

    async def wait(moved: Any) -> None:
        raise LookupError("gone")

    with pytest.raises(LookupError, match="gone"):
        await relay.relayed(wait, lambda: said.append(1))
    assert said == []


def test_only_a_changed_part_moves_and_the_first_look_is_the_baseline() -> None:
    moves: list[int] = []
    part = relay.telling(lambda state: state["level"], lambda: moves.append(1))
    for level, hum in ((0, 0), (0, 1), (1, 1), (1, 2)):
        part({"level": level, "hum": hum})
    assert len(moves) == 1
    whole = relay.telling(None, lambda: moves.append(1))
    assert whole({}) != whole({}) and len(moves) == 2


def test_it_speaks_only_for_a_cell_in_a_hosted_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []
    shell = SimpleNamespace(display_pub=SimpleNamespace(publish=sent.append))
    monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(get_ipython=lambda: shell))
    monkeypatch.setenv(KERNEL_VARIABLE, "1")
    say = relay.voice()
    assert say is not None
    say()
    assert sent == [{ACTIVITY_MIME: ""}]
    # 守护者托管在这台 kernel 里时，它的门也在这个进程里等：那不是此刻这一格在等。
    token = logs.DOOR.set("mcp")
    assert relay.voice() is None
    logs.DOOR.reset(token)
    # 别处的 IPython 没有守护者听；kernel 里起的脚本继承着环境变量，却没有 IPython。
    monkeypatch.delenv(KERNEL_VARIABLE)
    assert relay.voice() is None
    monkeypatch.setenv(KERNEL_VARIABLE, "1")
    monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(get_ipython=lambda: None))
    assert relay.voice() is None


async def _moves_again(handle: ObjectHandle[Any], read: Any) -> dict[str, Any]:
    """等 ``read`` 读到的最近一次动静有了，又换成另一个时刻；交回那一刻的状态。"""

    first: list[object] = []

    def again(state: Any) -> bool:
        moved = read(state)
        if moved is not None and not first:
            first.append(moved)
        return bool(first) and moved != first[0]

    woke = await loommux.wait(handle, again, done_within=40, longest_quiet=40)
    assert woke.reason == "reached", repr(woke)
    return dict(woke.state)


async def test_movement_deep_inside_reaches_the_outermost_cell_without_a_word_on_its_page(daemon: DaemonFactory, gate: GateFactory) -> None:
    held = gate()
    async with daemon(door=True) as hosted:
        a, b, c = [await hosted.kernel(name) for name in ("a", "b", "c")]
        innermost = TICKS.format(gate=str(held.path))
        middle = f"import loommux\nr = await loommux.cell(await Kernels.get('3'), {innermost!r}, done_within=50, longest_quiet=50)"
        outer = f"import loommux\nr = await loommux.cell(await Kernels.get('2'), {middle!r}, done_within=50, longest_quiet=50)"
        await a.submit(outer)

        now = await _moves_again(a, lambda state: state["cell"]["moved"])
        assert now["cell"]["status"] == "running" and now["output"] == [] and now["notices"] == []

        held.open()
        assert (await loommux.wait(a, done_within=40, longest_quiet=40)).output == ""
        told = await loommux.cell(a, "print(repr(Out[1]), Out.raw(1), r.reason)")
        assert told.output == "'' [] reached\n", repr(told)
        assert "tick" in (await c.snapshot())["output"][0] and (await b.snapshot())["output"] == []


async def test_a_wait_registered_as_a_watch_moves_the_watch_and_not_the_foreground(daemon: DaemonFactory, gate: GateFactory) -> None:
    held, front = gate("inner"), gate("front")
    async with daemon(door=True) as hosted:
        a = await hosted.kernel("a")
        await hosted.kernel("b")
        inner = TICKS.format(gate=str(held.path))
        registers = f"import loommux\nb = await Kernels.get('2')\nwatches.start('b', loommux.cell(b, {inner!r}, done_within=50, longest_quiet=50));\n"
        await a.submit(registers + front.awaits)

        now = await _moves_again(a, lambda state: state["watches"]["b"]["moved"] if "b" in state["watches"] else None)
        assert now["cell"]["status"] == "running" and now["cell"]["moved"] is None
        assert now["watches"]["b"]["output"] == [] and now["output"] == []
        held.open()
        front.open()
        assert (await loommux.wait(a, watches=["b"], done_within=40, longest_quiet=40)).reason == "reached"
