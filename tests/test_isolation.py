"""一台出错，只淹这一台：kernel 发来的消息逐条防着，读者与看护里没想到的错只结束那一台的这一生。

起真实的守护者与两台 kernel；每一条都核对兄弟照常、守护者的日志里有那一行（kernel-wait#017）。
设计见 :ref:`一台出错，只淹这一台`。
"""

from typing import Any

import pytest

import kernel_wait
from kernel_wait.keeper import supervision
from kernel_wait.keeper.process import KernelProcess

# 使用者代码能往 IOPub 发任何形状的消息：一条没有 text 的 stream，翻译器在 content["text"] 上抛 KeyError。
MALFORMED = (
    'k = get_ipython().kernel\nk.session.send(k.iopub_socket, "stream", {"name": "stdout"}, parent=k.get_parent("shell"))\nprint("sent")'
)


def _events(caplog: pytest.LogCaptureFixture, name: str) -> list[dict[str, Any]]:
    return [record.fields for record in caplog.records if getattr(record, "event", None) == name]  # pyright: ignore[reportAttributeAccessIssue]


async def _works(handle: Any) -> None:
    assert (await kernel_wait.cell(handle, "print(21 * 2)", timeout=30)).output == "42\n"


async def _dead(handle: Any) -> dict[str, Any]:
    woke = await kernel_wait.wait(handle, lambda state: state["status"] == "dead", timeout=30)
    assert woke.reason == "reached"
    return woke.state


async def test_a_message_the_reader_cannot_translate_is_skipped(daemon: Any, caplog: pytest.LogCaptureFixture) -> None:
    async with daemon() as hosted:
        a, b = await hosted.kernel("a"), await hosted.kernel("b")
        assert (await kernel_wait.cell(a, MALFORMED, timeout=30)).output == "sent\n"
        # 读这一页的 Agent 由 kernel 里的记录器报“没记全”：它用的是同一份翻译，在同一条消息上出同样的错。
        # 记录线程在那一格之后写库：那一格结束以后才说的在信箱里。
        told = await kernel_wait.wait(
            a, lambda state: any("没记全" in notice for notice in [*state["notices"], *state["mailbox"]]), timeout=10
        )
        assert told.reason == "reached"
        await _works(a)
        await _works(b)
    assert [(fields["kernel"], fields["channel"], fields["msg_type"]) for fields in _events(caplog, "reader.skipped")] == [
        ("a", "iopub", "stream")
    ]
    assert _events(caplog, "crash") == []


async def test_a_reader_that_breaks_ends_only_its_own_life(
    daemon: Any, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = supervision.pump

    async def broken(*_args: object) -> None:
        raise RuntimeError("读者坏了")

    async with daemon() as hosted:
        b = await hosted.kernel("b")
        monkeypatch.setattr(supervision, "pump", broken)
        await hosted.runtime.submit(hosted.keeper.create, "a", str(hosted.cwd))
        a = await hosted.client.get("a")
        state = await _dead(a)
        assert "守护者读这一生的消息时出错（RuntimeError: 读者坏了）" in state["error"]
        await _works(b)
        # 看护还在：修好以后 restart 起新的一生，照常用。
        monkeypatch.setattr(supervision, "pump", real)
        await a.restart()
        assert (await kernel_wait.wait(a, kernel_wait.is_idle, timeout=30)).reason == "reached"
        await _works(a)
    crashed = _events(caplog, "crash")
    assert [(fields["kernel"], fields["launch"], fields["where"]) for fields in crashed] == [("a", 1, "读这一生的消息")]


async def test_a_tending_that_breaks_ends_only_its_own_life(
    daemon: Any, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = KernelProcess.execute

    def execute(self: KernelProcess, source: str) -> str:
        if self._name == "a":
            raise RuntimeError("发不出去")
        return real(self, source)

    async with daemon() as hosted:
        a, b = await hosted.kernel("a"), await hosted.kernel("b")
        monkeypatch.setattr(KernelProcess, "execute", execute)
        woke = await kernel_wait.cell(a, "1", timeout=30)
        # 交出去的那一格随这一生没了，等它的人醒来；对象写明是守护者出的错。
        assert woke.state["cell"]["status"] == "lost"
        assert "守护者看护它时出错（RuntimeError: 发不出去）" in (await _dead(a))["error"]
        await _works(b)
        monkeypatch.setattr(KernelProcess, "execute", real)
        await a.restart()
        assert (await kernel_wait.wait(a, kernel_wait.is_idle, timeout=30)).reason == "reached"
        await _works(a)
    assert [(fields["kernel"], fields["where"]) for fields in _events(caplog, "crash")] == [("a", "看护它")]
