"""监视在 kernel 对象上的槽位：登记、约定与改约，结局归哪一格，什么时候退场（:ref:`kernel 对象只放此刻`）。

kernel 里登记它的那一头在 ``tests/in_kernel/prelude/test_watches.py``。

证明的规格：:ref:`状态 <kernel 对象::状态>`。
"""

from datetime import UTC, datetime, timedelta

from puppets import puppet_kernel, state

from loommux.contract.events import CellFinished, WatchCancelling, WatchFinished, WatchOutput, WatchReminded, WatchStarted


async def test_watches_stream_into_their_slots_and_a_new_watch_replaces_the_old() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await puppet.hears(
            WatchStarted("test", "cell-1", True),
            WatchOutput("test", "1 passed\n"),
            WatchOutput("test", "2 passed\n"),
            WatchFinished("test", "ok", None),
        )
        assert (await state(handle))["watches"]["test"] == {
            "status": "ok",
            "output": ["1 passed\n2 passed\n"],
            "error": None,
            "ticket": "cell-1",
            "full_output": True,
            "started": None,
            "finished": None,
            "asleep": 0,
            "kind": "plain",
            "remind": None,
            "belongs": None,
            "delivered": False,
            "reminded_by": None,
            "cancelling": False,
            "moved": None,
        }
        # 新登记的同名监视换掉旧的：登记它的格子与它的约定都是新的。
        await puppet.hears(WatchStarted("test", None, False))
        assert (await state(handle))["watches"]["test"] == {
            "status": "running",
            "output": [],
            "error": None,
            "ticket": None,
            "full_output": False,
            "started": None,
            "finished": None,
            "asleep": 0,
            "kind": "plain",
            "remind": None,
            "belongs": None,
            "delivered": False,
            "reminded_by": None,
            "cancelling": False,
            "moved": None,
        }


async def test_a_watch_that_ends_while_a_cell_runs_leaves_when_the_next_cell_comes_in() -> None:
    # 结局归它结束时正在跑的那一格；结局送到了，那一格过去、再交进来一格时退场（:ref:`kernel 对象只放此刻`）。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(
            WatchStarted("quick", "cell-1", False),
            WatchStarted("slow", "cell-1", False),
            WatchFinished("quick", "ok", None),
            CellFinished("cell-1", "ok", None),
        )
        assert sorted((await state(handle))["watches"]) == ["quick", "slow"]
        await handle.delivered(["quick"])
        await handle.submit("b")
        # 还在跑的照旧留着。
        assert sorted((await state(handle))["watches"]) == ["slow"]


async def test_an_ending_not_yet_delivered_stays_and_belongs_to_the_next_cell_until_a_page_brings_it() -> None:
    # 读的人没等到第 1 格的最后一页就交了第 2 格：没送到的信不随监视退场，归第 2 格；被取消的不是信，照常退场
    # （:ref:`约定与安灯：活过了等待的监视`）。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(
            WatchStarted("short", "cell-1", False, remind=100),
            WatchStarted("gone", "cell-1", False, remind=100),
            WatchFinished("short", "ok", None),
            WatchFinished("gone", "cancelled", None),
            CellFinished("cell-1", "ok", None),
        )
        await handle.submit("b")
        watches = (await state(handle))["watches"]
        assert sorted(watches) == ["short"] and watches["short"]["belongs"] == "cell-2"
        await puppet.hears(CellFinished("cell-2", "ok", None))
        await handle.submit("c")
        assert (await state(handle))["watches"]["short"]["belongs"] == "cell-3"
        await handle.delivered(["short"])
        await puppet.hears(CellFinished("cell-3", "ok", None))
        await handle.submit("d")
        assert (await state(handle))["watches"] == {}


async def test_a_watch_that_ends_between_cells_stays_for_the_next_cell_and_leaves_after_it() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(WatchStarted("late", "cell-1", False), CellFinished("cell-1", "ok", None), WatchFinished("late", "ok", None))
        await handle.submit("b")
        assert (await state(handle))["watches"]["late"]["status"] == "ok"
        # 第 2 格的那一页以信送了它。
        await handle.delivered(["late"])
        await puppet.hears(CellFinished("cell-2", "ok", None))
        await handle.submit("c")
        assert (await state(handle))["watches"] == {}

        # 同名的新监视在两格之间结束过的那个名字下登记、在格子里结束：它归这一格，下一格就退场。
        await puppet.hears(WatchStarted("late", "cell-3", False), CellFinished("cell-3", "ok", None), WatchFinished("late", "ok", None))
        await handle.submit("d")
        await puppet.hears(WatchStarted("late", "cell-4", False), WatchFinished("late", "ok", None), CellFinished("cell-4", "ok", None))
        await handle.delivered(["late"])
        await handle.submit("e")
        assert (await state(handle))["watches"] == {}


async def test_a_watch_lost_to_a_restart_stays_for_the_new_lifes_first_cell() -> None:
    # 重启时还在跑的记为丢了：那时没有格子在跑，同样过了下一格才退场，点名等它的人在那之前读得到它随上一生丢了。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(WatchStarted("slow", "cell-1", False))
        await handle.restart()
        await puppet.ready(2, 4343)
        assert (await state(handle))["watches"]["slow"]["status"] == "lost"
        await handle.submit("b")
        assert (await state(handle))["watches"]["slow"]["status"] == "lost"
        await puppet.hears(CellFinished("cell-2", "ok", None), launch=2)
        await handle.submit("c")
        assert (await state(handle))["watches"] == {}


async def test_a_watch_records_whether_it_is_waited_for_now_kept_for_later_or_a_service() -> None:
    # :ref:`约定与安灯：活过了等待的监视`：普通的此刻就等，它的约定时刻是登记它的那一格结束的时刻；带约定的约在登记时刻
    # 加上秒数；服务没有约定。
    t0 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=2)
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(
            WatchStarted("plain", "cell-1", False, t0),
            WatchStarted("later", "cell-1", False, t0, remind=90),
            WatchStarted("web", "cell-1", False, t0, service=True),
        )
        watches = (await state(handle))["watches"]
        assert [(watches[name]["kind"], watches[name]["remind"]) for name in ("plain", "later", "web")] == [
            ("plain", None),
            ("appointment", t0 + timedelta(seconds=90)),
            ("service", None),
        ]
        await puppet.hears(CellFinished("cell-1", "ok", None, t1))
        watches = (await state(handle))["watches"]
        assert [watches[name]["remind"] for name in ("plain", "later", "web")] == [t1, t0 + timedelta(seconds=90), None]


async def test_a_new_appointment_moves_the_time_and_leaves_services_and_ended_watches_alone() -> None:
    t0 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    t5 = t0 + timedelta(seconds=5)
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(
            WatchStarted("plain", "cell-1", False, t0),
            WatchStarted("web", "cell-1", False, t0, service=True),
            WatchStarted("done", "cell-1", False, t0),
            WatchFinished("done", "ok", None, t0),
        )
        for name in ("plain", "web", "done"):
            await puppet.hears(WatchReminded(name, 60, t5))
        watches = (await state(handle))["watches"]
        # 普通的改约以后就是带约定的：它不再拖住格子，到点才亮。
        assert (watches["plain"]["kind"], watches["plain"]["remind"]) == ("appointment", t5 + timedelta(seconds=60))
        assert (watches["web"]["kind"], watches["web"]["remind"]) == ("service", None)
        assert (watches["done"]["kind"], watches["done"]["remind"]) == ("plain", None)


async def test_a_new_appointment_remembers_its_cell_and_a_cancel_request_marks_a_running_watch_handled() -> None:
    # :ref:`约定与安灯：活过了等待的监视`：改约它的那一格的那一页上不亮；取消从请求那一刻起就算处理过，不等它落地。
    t0 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(
            WatchStarted("train", "cell-1", False, t0),
            WatchStarted("done", "cell-1", False, t0),
            WatchFinished("done", "ok", None, t0),
            WatchReminded("train", 0, t0, "cell-1"),
        )
        assert (await state(handle))["watches"]["train"]["reminded_by"] == "cell-1"
        for name in ("train", "done"):
            await puppet.hears(WatchCancelling(name, t0))
        watches = (await state(handle))["watches"]
        assert (watches["train"]["cancelling"], watches["done"]["cancelling"]) == (True, False)


async def test_the_ending_of_a_watch_belongs_to_the_cell_it_ended_in_or_else_to_the_next_cell() -> None:
    # 结束的信送到哪一页，与结局归哪一格是同一条规矩（:ref:`kernel 对象只放此刻`）。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(
            WatchStarted("quick", "cell-1", False),
            WatchStarted("late", "cell-1", False, remind=30),
            WatchFinished("quick", "ok", None),
            CellFinished("cell-1", "ok", None),
            WatchFinished("late", "error", "boom"),
        )
        watches = (await state(handle))["watches"]
        assert (watches["quick"]["belongs"], watches["late"]["belongs"]) == ("cell-1", None)
        await handle.submit("b")
        assert (await state(handle))["watches"]["late"]["belongs"] == "cell-2"


async def test_a_page_that_drew_an_ending_says_so_and_only_endings_are_marked() -> None:
    # 等它的那次调用已经把结局画在读的人眼前：信不再送第二次（:ref:`约定与安灯：活过了等待的监视`）。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("a")
        await puppet.hears(WatchStarted("done", "cell-1", False), WatchStarted("busy", "cell-1", False), WatchFinished("done", "ok", None))
        touched = (await state(handle))["touched"]
        await handle.delivered(["done", "busy", "never"])
        now = await state(handle)
        assert (now["watches"]["done"]["delivered"], now["watches"]["busy"]["delivered"]) == (True, False)
        # 读的人看了一页，不是对 kernel 做了什么。
        assert now["touched"] == touched
