"""日志的约定：事件只有目录里的一份说法，一条记录两种写法，读回来还是同一条。

见 :ref:`日志：发生过什么，写给看守的人与复盘的人`。

终端上人读的一行与 JSON 一行是同一条记录。
"""

import ast
import contextvars
import json
import logging
import re
from datetime import datetime
from pathlib import Path

import pytest
from logbook import made
from project import SOURCE

from loommux.contract import logs


def _events() -> list[tuple[Path, int, ast.Call]]:
    found = []
    for path in sorted(SOURCE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            match node:
                case ast.Call(func=ast.Attribute(value=ast.Name(id="logs"), attr="event")):
                    found.append((path, node.lineno, node))
                case _:
                    pass
    return found


def test_every_event_written_in_the_source_is_in_the_catalog_with_its_fields() -> None:
    calls = _events()
    assert calls, "源码里一处 logs.event 也没有"
    for path, line, call in calls:
        where = f"{path.relative_to(SOURCE)}:{line}"
        match call.args:
            case [_, ast.Constant(value=str(name))]:
                pass
            case _:
                pytest.fail(f"{where}：事件名要写成字面的字符串，测试才扫得到")
        assert name in logs.CATALOG and name != "log", f"{where}：{name} 不在目录里"
        # ** 展开的字段（观察者的请求行）这里看不见，由请求行的测试拿真记录核对。
        written = {keyword.arg for keyword in call.keywords if keyword.arg is not None} - {"error"}
        assert written <= set(logs.CATALOG[name].fields), f"{where}：{name} 的字段 {written - set(logs.CATALOG[name].fields)} 不在目录里"


def test_values_tables_only_name_fields_the_event_has() -> None:
    for entry in logs.CATALOG.values():
        assert set(entry.values) <= set(entry.fields), entry.name
        assert re.fullmatch(r"[a-z_]+(\.[a-z_]+)*", entry.name), entry.name


def test_the_reasons_for_no_lifeline_are_exactly_the_ones_written_or_handed_back() -> None:
    # lifeline 把平台交回的原因原样写成 lifeline.absent 的 why（in_kernel/lifeline.py）：写的是变量，上面那条扫不到它的取值。
    # 取值表要恰好是源码里字面写下的，加上各种边界的 guard_life 交回的字面量：加一种边界、多一种原因，或哪个原因没人交回了，这里报。
    written = {
        keyword.value.value
        for _, _, call in _events()
        if isinstance(name := call.args[1], ast.Constant) and name.value == "lifeline.absent"
        for keyword in call.keywords
        if keyword.arg == "why" and isinstance(keyword.value, ast.Constant)
    }
    handed: dict[str, str] = {}
    for path in sorted((SOURCE / "platforms").rglob("in_kernel.py")):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(function, ast.FunctionDef) and function.name == "guard_life":
                for node in ast.walk(function):
                    if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        handed[node.value.value] = str(path.relative_to(SOURCE))
    assert written and handed, "源码里没有写下的原因或平台交回的原因：扫法错了"
    assert set(logs.CATALOG["lifeline.absent"].values["why"]) == written | handed.keys(), handed


def _record(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    [record] = caplog.records
    return record


def test_one_record_written_two_ways(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("loommux.test")
    with caplog.at_level(logging.INFO):
        logs.event(logger, "kernel.launched", kernel="7", launch=1, pid=41233, seconds=0.8, parent=None)
    record = _record(caplog)
    assert (record.levelno, record.getMessage()) == (logging.INFO, "拉起")

    line = logs.TerminalFormatter("守护者").format(record)
    assert re.fullmatch(
        r"\d\d:\d\d:\d\d\.\d{3} INFO    守护者\s+kernel\.launched\s+拉起  kernel=7 launch=1 pid=41233 seconds=0\.8", line
    ), line

    written = json.loads(logs.JsonFormatter("kernel 7").format(record))
    # kernel 往守护者交的那一份不带 daemon：守护者读进来以后，由文件出口写上。
    assert "daemon" not in written
    assert written["event"] == "kernel.launched"
    assert written["process"] == "kernel 7"
    assert written["level"] == "INFO"
    assert written["logger"] == "loommux.test"
    # 空的字段终端上不印，JSON 里照实是 null：复盘数“没有父 kernel 的”要它。
    assert written["fields"] == {"kernel": "7", "launch": 1, "pid": 41233, "seconds": 0.8, "parent": None}
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d", written["time"])


def test_values_with_spaces_stay_one_pair_and_tracebacks_follow(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("loommux.test")
    try:
        raise RuntimeError("起不来")
    except RuntimeError as error:
        with caplog.at_level(logging.INFO):
            logs.event(logger, "crash", where="线程 loommux history", error=error)
    record = _record(caplog)
    first, *trace = logs.TerminalFormatter("守护者").format(record).splitlines()
    assert first.endswith('崩溃  where="线程 loommux history"'), first
    assert trace[0] == "Traceback (most recent call last):" and trace[-1] == "RuntimeError: 起不来"
    assert json.loads(logs.JsonFormatter("守护者").format(record))["traceback"].endswith("RuntimeError: 起不来")


def test_a_mapping_value_is_one_pair_of_compact_json(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logs.event(
            logging.getLogger("loommux.test"), "recycle.policy", group="undeclared", filter={"idle_minutes": 1, "away_minutes": None}
        )
    line = logs.TerminalFormatter("守护者").format(_record(caplog))
    assert line.endswith('group=undeclared filter={"idle_minutes":1,"away_minutes":null}'), line


def test_a_value_that_would_break_the_pairs_apart_is_quoted(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logs.event(logging.getLogger("loommux.test"), "kernel.created", cwd="", description="a=b", parent={"在": Path("/w")})
    line = logs.TerminalFormatter("守护者").format(_record(caplog))
    assert line.endswith('申请  cwd="" description="a=b" parent={"在":"/w"}'), line


def test_the_terminal_lines_up_by_the_width_a_reader_sees() -> None:
    # 汉字占两格：进程名是“守护者”还是 kernel 7，事件名都从同一列起。时间是写下它的那一刻。
    record = logging.makeLogRecord({"name": "x", "levelname": "INFO", "msg": "一句话", "event": "daemon.stopping", "fields": {}})
    record.created, record.msecs = datetime(2026, 12, 2, 15, 4, 5).timestamp(), 7.0  # noqa: DTZ001 - 终端上印的是本地时间
    assert logs.TerminalFormatter("守护者").format(record) == "15:04:05.007 INFO    守护者      daemon.stopping     一句话"
    assert logs.TerminalFormatter("kernel 7").format(record) == "15:04:05.007 INFO    kernel 7    daemon.stopping     一句话"
    # 比那一列还长的名字，后面仍隔着一个空格。
    record.event = "kernel.boundary_missing"
    assert logs.TerminalFormatter("kernel 12/34/56").format(record).endswith("kernel 12/34/56 kernel.boundary_missing 一句话")


def test_where_it_happens_comes_first_and_is_taken_from_the_context(caplog: pytest.LogCaptureFixture) -> None:
    # 哪台、第几次拉起、走哪扇门由上下文带着，写的地方不手传；依赖库在这里说的话也带上。
    def work() -> None:
        logs.KERNEL.set("7")
        logs.LAUNCH.set(2)
        logs.DOOR.set("mcp")
        logs.event(logging.getLogger("loommux.test"), "cell.submitted", ticket="cell-1")
        logging.getLogger("hypermorph").warning("库说的话")

    with caplog.at_level(logging.INFO), caplog.filtering(logs.Context()):
        contextvars.copy_context().run(work)
        logs.event(logging.getLogger("loommux.test"), "kernel.launched", pid=1, launch=3, kernel="8")
    ours, library, named = caplog.records
    assert list(ours.fields.items()) == [("kernel", "7"), ("launch", 2), ("door", "mcp"), ("ticket", "cell-1")]  # pyright: ignore[reportAttributeAccessIssue]
    # 记录要经过几个出口，后一个出口可能在别的上下文里：第一次带上的不改。自己的事件已经有字段，不再带一份。
    logs.Context().filter(library)
    assert logs.TerminalFormatter("守护者").format(library).endswith("库说的话  logger=hypermorph kernel=7 launch=2 door=mcp")
    assert not hasattr(ours, "context")
    assert list(named.fields) == ["kernel", "launch", "pid"]  # pyright: ignore[reportAttributeAccessIssue]


def test_a_record_points_at_the_line_that_wrote_it(caplog: pytest.LogCaptureFixture) -> None:
    # 不是 contract/logs.py 里的那一行：照出处去找的人要看的是写它的地方。
    with caplog.at_level(logging.INFO):
        logs.event(logging.getLogger("loommux.test"), "daemon.stopping")
    record = _record(caplog)
    assert (Path(record.pathname), record.funcName) == (Path(__file__), "test_a_record_points_at_the_line_that_wrote_it")


def test_the_file_says_which_daemon_wrote_it_and_how_many_were_dropped() -> None:
    record = made("交到了")
    record.dropped = 2
    record.fields, record.event = {"cwd": Path("/工作")}, "kernel.created"
    line = logs.JsonFormatter("守护者", daemon="2026-12-02T15:04:05").format(record)
    assert '"/工作"' in line, line
    written = json.loads(line)
    assert (written["daemon"], written["dropped"]) == ("2026-12-02T15:04:05", 2)
    assert logs.record_from_json(line, "kernel 7").dropped == 2  # pyright: ignore[reportAttributeAccessIssue]
    # 没有丢的不写这一项，读回来是零。
    plain = logs.JsonFormatter("守护者").format(made("一条"))
    assert "dropped" not in json.loads(plain) and logs.record_from_json(plain, "kernel 7").dropped == 0  # pyright: ignore[reportAttributeAccessIssue]


def test_a_name_missing_from_the_catalog_is_written_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logs.event(logging.getLogger("loommux.test"), "kernel.vanished", kernel="7")
    record = _record(caplog)
    assert (record.levelno, record.event, record.getMessage()) == (logging.WARNING, "log", "目录里没有的事件 kernel.vanished")  # pyright: ignore[reportAttributeAccessIssue]


def test_a_library_record_is_written_as_log_with_its_logger(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logging.getLogger("anycorn.error").info("Running on %s", "http://127.0.0.1:1")
    line = logs.TerminalFormatter("守护者").format(_record(caplog))
    assert re.search(r"INFO    守护者\s+log\s+Running on http://127\.0\.0\.1:1  logger=anycorn\.error$", line), line


def test_a_json_line_comes_back_as_the_same_record(caplog: pytest.LogCaptureFixture) -> None:
    try:
        raise RuntimeError("回溯是文字")
    except RuntimeError as error:
        with caplog.at_level(logging.INFO):
            logs.event(logging.getLogger("loommux.in_kernel.history"), "history.unrecorded", number=3, error=error)
    line = logs.JsonFormatter("kernel 7").format(_record(caplog))
    back = logs.record_from_json(line, "kernel 7")
    assert (back.name, back.levelno, back.event, back.fields, back.origin) == (  # pyright: ignore[reportAttributeAccessIssue]
        "loommux.in_kernel.history",
        logging.WARNING,
        "history.unrecorded",
        {"number": 3},
        "kernel 7",
    )
    # 还原以后两种写法照样写得出，时间是写下它的那一刻。
    assert logs.TerminalFormatter("守护者").format(back) == logs.TerminalFormatter("kernel 7").format(_record(caplog))
    assert json.loads(logs.JsonFormatter("守护者").format(back)) == json.loads(line)


@pytest.mark.parametrize("nanoseconds", [457_999_600, 999_999_600], ids=["end-of-a-millisecond", "end-of-a-second"])
def test_both_ways_of_writing_a_record_say_the_same_millisecond(nanoseconds: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logging.time, "time_ns", lambda: 1_781_000_000 * 10**9 + nanoseconds)  # pyright: ignore[reportAttributeAccessIssue]
    record = made("一条")
    on_terminal = logs.TerminalFormatter("kernel 7").format(record).split()[0]
    assert json.loads(logs.JsonFormatter("kernel 7").format(record))["time"].split("T")[1].startswith(on_terminal)


def test_a_line_that_does_not_parse_is_kept_as_it_is() -> None:
    back = logs.record_from_json('{"time": "2026-12-02T15:', "kernel 7")
    line = logs.TerminalFormatter("守护者").format(back)
    assert re.search(r'WARNING kernel 7\s+log\s+\{"time": "2026-12-02T15:  logger=loommux$', line), line
    # 当作警告交给各个出口，时刻是读到它的此刻。
    assert back.levelno == logging.WARNING and 0 <= back.msecs < 1000
