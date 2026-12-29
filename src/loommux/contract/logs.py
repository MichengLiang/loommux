"""日志的约定：一条记录的形状、事件目录与两种写法（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。

守护者与 kernel 两种进程都照这里说话：写日志的地方只给事件名与字段，级别与那一句话从目录里取；终端上人读的一行与 JSON 一行
是同一条记录的两种写法。复盘的查询也照这张目录写，所以事件只有这一份说法。
"""

from __future__ import annotations

import json
import logging
import time
import unicodedata
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime

# 哪台 kernel、第几次拉起、走哪扇门：由开始做这件事的地方放进上下文（看护任务、重新拉起、门的中间件与工具、回收器），
# 写日志的地方不手传；Hypermorph 起任务时复制调用者的上下文，命令里写的事件也带上（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。
KERNEL: ContextVar[str | None] = ContextVar("loommux_kernel", default=None)
LAUNCH: ContextVar[int | None] = ContextVar("loommux_launch", default=None)
DOOR: ContextVar[str | None] = ContextVar("loommux_door", default=None)
# protocol：对象协议（IPython 的 loommux 与 Kernels、页面、检查器）；route：三条交回那一页的路由（命令行、curl）；
# mcp：MCP 门；auto：自动回收。
DOORS = ("protocol", "route", "mcp", "auto")
_FIRST = {"kernel": 0, "launch": 1, "door": 2}

# 同一步在日志里用稳定的名字，在 kernel 的 error 里用中文。复查只记用时，不替代原来失败的那一步。
LAUNCH_STAGES = {
    "spawn": "创建进程",
    "channels": "建立通信通道",
    "ready": "等待 Jupyter 就绪",
    "boundary": "取得边界和守夜人信息",
    "open_subshell": "申请子壳",
    "kernel_info": "查询版本",
}


@dataclass(frozen=True)
class Event:
    """目录里的一项：事件名、级别、给人读的一句话、字段名，有取值表的字段连同取值。"""

    name: str
    level: int
    sentence: str
    fields: tuple[str, ...] = ()
    values: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


# 前五个是醒来的原因（``Wakeup.reason``）；refused、abandoned（等的人在拿到那一页之前走开）与 failed（别的错交回了调用方，
# 例如连不上守护者）是请求自己的结局。
OUTCOMES = ("reached", "ended", "quiet", "overdue", "called", "refused", "abandoned", "failed")
# 拒收的代码：调用方收到的是一句中文，复盘要数的是这一个值。
REASONS = (
    "busy",
    "glance_busy",
    "starting",
    "restarting",
    "stopping",
    "dead",
    "failed",
    "header_syntax",
    "header_kernel",
    "missing",
    "no_default",
    "default_gone",
)
_REQUEST = (
    "kernel",
    "door",
    "ticket",
    "outcome",
    "reason",
    "busy_with",
    "started",
    "seconds",
    "asleep",
    "done_within",
    "longest_quiet",
    "written",
    "watches",
    "full_output",
    "lines",
)
_REQUEST_VALUES = {"outcome": OUTCOMES, "reason": REASONS, "door": DOORS}
_CELL_STATUS = {"status": ("ok", "error", "aborted", "lost")}

INFO, WARNING, ERROR = logging.INFO, logging.WARNING, logging.ERROR

CATALOG: dict[str, Event] = {
    event.name: event
    for event in (
        Event("cell.request", INFO, "交一格", _REQUEST, _REQUEST_VALUES),
        Event("look.request", INFO, "看一眼", _REQUEST, _REQUEST_VALUES),
        Event("wait.request", INFO, "等", _REQUEST, _REQUEST_VALUES),
        # where 是那一页上的坐标（Out[3]、look-2、watch train）；画页的地方不知道是哪台 kernel，同一进程里紧跟着的请求行有。
        Event("page.omitted", INFO, "那一页省略了输出", ("kernel", "ticket", "where", "tokens")),
        Event("cell.submitted", INFO, "收到一格", ("kernel", "ticket", "door", "full_output", "lines")),
        Event("look.submitted", INFO, "收到一眼", ("kernel", "ticket", "door", "full_output", "lines")),
        # 三样时间：started 是墙上的几点开始（:func:`moment`），seconds 是干活的秒数，asleep 是中间睡着的秒数，没睡过为空
        # （:ref:`每一件事的三样时间`）。
        Event("cell.finished", INFO, "一格结束", ("kernel", "ticket", "number", "status", "started", "seconds", "asleep"), _CELL_STATUS),
        Event("look.finished", INFO, "一眼结束", ("kernel", "ticket", "status", "started", "seconds", "asleep"), _CELL_STATUS),
        Event("watch.registered", INFO, "登记监视", ("kernel", "name", "ticket")),
        Event(
            "watch.finished",
            INFO,
            "监视结束",
            ("kernel", "name", "ticket", "status", "started", "seconds", "asleep"),
            {"status": ("ok", "error", "cancelled", "lost")},
        ),
        Event("kernel.created", INFO, "申请", ("kernel", "description", "parent", "cwd", "door")),
        Event(
            "kernel.create_refused",
            INFO,
            "申请被拒",
            ("parent", "cwd", "reason", "door"),
            # leaving：守护者正在退出，不再受理。
            {"reason": ("no_parent", "no_directory", "leaving")},
        ),
        # 每一次拉起成功都是这一条，launch 大于 1 就是重启以后的那一生；按下重启的那一刻另记 kernel.restarted，它带着门。
        Event("kernel.launched", INFO, "拉起", ("kernel", "launch", "pid", "python", "ipython", "seconds")),
        Event("kernel.restarted", INFO, "按下重启", ("kernel", "door", "launch")),
        Event(
            "kernel.launch_failed",
            WARNING,
            "起不来",
            ("kernel", "launch", "stale", "stage", "seconds", "stage_seconds", "error_type", "process_state"),
            {"stage": tuple(LAUNCH_STAGES), "process_state": ("not_started", "alive", "exited", "unknown")},
        ),
        Event("kernel.died", WARNING, "进程自己退出了", ("kernel", "launch", "code")),
        Event("kernel.boundary_missing", WARNING, "认不出这一生的边界，回收时可能漏进程", ("kernel", "launch")),
        Event("kernel.unread", WARNING, "读不出它的用量，看板留着上一次的", ("kernel", "launch")),
        Event("kernel.interrupted", INFO, "中断", ("kernel", "door")),
        # 申请时的描述在 kernel.created，此后每改一次一条：复盘照号读到它当时在做什么。
        Event("kernel.described", INFO, "改描述", ("kernel", "description", "door")),
        # 信的正文不记，同格子的源码；sender 是寄信那条连接的署名：一台 kernel 的号，或一个人的名字。
        Event("letter.posted", INFO, "寄信", ("kernel", "sender", "door")),
        Event("kernel.recycled", INFO, "回收", ("kernel", "door")),
        # 重启、回收、守护者退出各一条，在进程都收掉以后；launch 是收掉的那一生。left：请它退出以后，kernel 自己走了没有，没有请过的为空（本来就不在、
        # 还没就绪、有人催守护者快走）；killed：强收时里面还剩几个，不算守夜人，数不出时为空。
        Event("kernel.ended", INFO, "收完这一生", ("kernel", "launch", "left", "killed", "seconds")),
        # code 是 daemon 对象上的那一句：版本、提交与换上的时刻。与正用着的一字不差、没有换的不记。
        Event("code.refreshed", INFO, "此后的 kernel 换用盘上此刻的代码", ("code", "door")),
        # keeper_outdated：约定变了，要重启守护者；broken：不成语法，或试开没起来。said 是说给调用方的那一句。
        Event("code.refresh_refused", INFO, "kernel 的代码没换", ("reason", "said", "door"), {"reason": ("keeper_outdated", "broken")}),
        Event("recycle.policy", INFO, "自动回收的筛选", ("group", "filter", "door")),
        Event("recycle.auto", INFO, "自动回收", ("kernel", "group", "filter")),
        # operated_since：回收器看到以后有人用过它；recycling：已经在回收；gone：已经不在。
        Event("recycle.skipped", INFO, "自动回收没收", ("kernel", "reason"), {"reason": ("operated_since", "recycling", "gone")}),
        # 为什么收在前（recycle.auto、recycle.parent_gone），收了什么在后（kernel.recycled，门是 auto）。
        Event("recycle.parent_gone", INFO, "父 kernel 在回收或不在了，子 kernel 跟着回收", ("kernel", "parent")),
        Event("presence.held", INFO, "按住在场", ("kernel", "door")),
        Event("presence.released", INFO, "松开在场", ("kernel", "door")),
        Event("notice.over_budget", INFO, "环境的话超了上界", ("kernel", "speaker", "over")),
        # client、version、protocol 是对面在开口的那个请求里自报的；没见过那个请求（守护者重启以前的会话）或没报时为空。
        Event("mcp.session.opened", INFO, "MCP 会话开始", ("session", "client", "version", "protocol")),
        Event("mcp.session.forgotten", INFO, "MCP 会话空闲太久，忘掉", ("session", "idle")),
        Event("mcp.protocol_tried", INFO, "客户端以这扇门不说的协议问了一次", ("client", "version", "protocol")),
        Event("mcp.default", INFO, "会话的默认", ("session", "kernel")),
        Event("history.unrecorded", WARNING, "这一格的输出没记全", ("number",)),
        # 执行请求的处理函数冲出中断或异常、回执还没发：kernel 补了一份（loommux#026）。landed 是冲出来的那一段在正文之前还是之后；不计号的执行分不出，记 uncounted。
        Event(
            "cell.reply_supplied",
            WARNING,
            "处理函数没发回执就结束了，kernel 补了一份",
            ("number", "landed"),
            {"landed": ("before", "after", "uncounted")},
        ),
        # 守护者这一侧的同一件事：kernel 发来一条译不了的消息（使用者代码能发任何形状的消息），跳过它接着读。
        Event("reader.skipped", WARNING, "读者译不了一条消息，跳过它", ("kernel", "launch", "channel", "msg_type")),
        Event(
            "lifeline.absent",
            WARNING,
            "没有守夜人：守护者不在时这一生没有人收",
            ("why",),
            # no_daemon：不知道守护者的进程号；其余是各平台的 guard_life 交回的原因（tests/contract/test_logs.py 核对两边一致）。
            # not_own_scope（Linux）：kernel 不在它自己的 scope 里，写 cgroup.kill 会收错；not_own_group（macOS）：kernel 不是它自己
            # 进程组的组长，对这个组发 SIGKILL 会收错。
            {"why": ("no_daemon", "not_own_scope", "not_own_group")},
        ),
        # 用的是哪个配置目录、怎样来的（往上找到、点名、没有），像 git rev-parse --show-toplevel 回答在哪个仓库里。
        Event("daemon.config", INFO, "配置", ("directory", "how", "boundary"), {"how": ("found", "named", "none")}),
        Event("daemon.listening", INFO, "开始听", ("url", "level")),
        # started 是睡着的时刻，asleep 是睡了几秒；记录的时间是醒来以后发现的那一刻。
        Event("host.slept", INFO, "电脑睡了一觉", ("started", "asleep")),
        # 绑不上端口，守护进程不启动：多半是同一个配置已经有一台在听。reason 是系统给的原因（strerror），不带回溯：不是程序的错。
        # 不叫 error：event 的 error 参数收的是异常，连同回溯写下。
        Event("daemon.unbound", ERROR, "听不了，不启动", ("url", "reason")),
        Event("daemon.stopping", INFO, "收尾", ()),
        Event("daemon.stopped", INFO, "收完", ("kernels",)),
        # 收尾途中第三次停下请求：Hypermorph 接住前两次，第三次落回默认处理，收尾没有走完，入口以 130 退出。
        Event("daemon.forced", WARNING, "强行打断，收尾没走完", ()),
        Event("crash", ERROR, "崩溃", ("where",)),
        # kernel 的写端是非阻塞的：管道满时那一条丢掉，丢了几条随下一条交过来，守护者记成这一条。
        Event("log.dropped", WARNING, "kernel 的记录在管道满时丢了几条", ("kernel", "count")),
        # 依赖库（Hypermorph、Anycorn、jupyter_client）自己说的话没有事件名：一句话是它的原话，级别是它给的。
        Event("log", INFO, "", ("logger",)),
    )
}


def event(logger: logging.Logger, name: str, /, *, error: BaseException | None = None, **fields: object) -> None:
    """写一条目录里的事件：级别与一句话取自目录，``fields`` 是这一条的字段，``error`` 连同回溯写下。

    目录里没有的名字不抛（写日志的地方常在命令里，抛出会让事务回滚、拒掉使用者的格子），记成 ``log``，原名留在那一句话里；
    名字与字段在测试里扫源码核对。
    """

    known = CATALOG.get(name)
    entry = known if known is not None else CATALOG["log"]
    level = entry.level if known is not None else WARNING
    sentence = entry.sentence if known is not None else f"目录里没有的事件 {name}"
    # stacklevel=2：记录的出处（文件与行）是调用的那一处，不是这里。
    said = {**_context(), **fields}
    # 是哪台、第几次拉起、走哪扇门总在最前：终端上一眼对得齐，其余照写的顺序。
    ordered = {key: said[key] for key in sorted(said, key=lambda key: _FIRST.get(key, len(_FIRST)))}
    logger.log(level, sentence, exc_info=error, extra={"event": entry.name, "fields": ordered}, stacklevel=2)


def moment(at: datetime | None) -> str | None:
    """字段里的一个时刻，写法同记录自己的时间：本地时区，到毫秒。"""

    return None if at is None else at.astimezone().isoformat(timespec="milliseconds")


def _context() -> dict[str, object]:
    said = {"kernel": KERNEL.get(), "launch": LAUNCH.get(), "door": DOOR.get()}
    return {key: value for key, value in said.items() if value is not None}


class Context(logging.Filter):
    """给依赖库的记录带上此刻的上下文：Hypermorph 在一台 kernel 的任务里说的话，也写得出是哪一台。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "event", None) is None and not hasattr(record, "context"):
            record.context = _context()
        return True


def _parts(record: logging.LogRecord) -> tuple[str, str, dict[str, object]]:
    """一条记录的事件名、一句话与字段；依赖库的记录记成 ``log``，带上它的 logger 名。"""

    name = getattr(record, "event", None)
    if name is None:
        return "log", record.getMessage(), {"logger": record.name, **getattr(record, "context", {})}
    return name, record.getMessage(), dict(getattr(record, "fields", {}))


def _traceback(formatter: logging.Formatter, record: logging.LogRecord) -> str | None:
    # 经管道交来的 kernel 记录没有异常对象，回溯已经是文字，放在 exc_text 里。
    if record.exc_info:
        return formatter.formatException(record.exc_info)
    return record.exc_text or None


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(character) in "WF" else 1 for character in text)


def _pad(text: str, columns: int) -> str:
    return text + " " * max(1, columns - _width(text))


def _value(value: object) -> str:
    # 字典与列表写成不带空格的 JSON：带了空格就要再套一层引号，读的人看到的是转义过两次的字。
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
    # 空的、带空白或等号的值加引号：一行按空白切开仍是一个个 键=值。
    if not text or any(character.isspace() or character == "=" for character in text):
        return json.dumps(text, ensure_ascii=False)
    return text


class TerminalFormatter(logging.Formatter):
    """终端上人读的一行：时间、级别、进程、事件名、一句话、字段；出错时下面接回溯。空的字段不印。"""

    def __init__(self, process: str) -> None:
        super().__init__()
        self._process = process

    def format(self, record: logging.LogRecord) -> str:
        name, sentence, fields = _parts(record)
        stamp = time.strftime("%H:%M:%S", time.localtime(record.created)) + f".{int(record.msecs):03d}"
        pairs = " ".join(f"{key}={_value(value)}" for key, value in fields.items() if value is not None)
        line = f"{stamp} {record.levelname:<7} {_pad(getattr(record, 'origin', self._process), 12)}{_pad(name, 20)}{sentence}"
        line = f"{line}  {pairs}" if pairs else line
        trace = _traceback(self, record)
        return f"{line}\n{trace}" if trace else line


class JsonFormatter(logging.Formatter):
    """JSON 一行：kernel 往守护者交、以后的文件出口都用它；时间带时区，复盘按它跨天排序。

    ``daemon`` 是这是哪一次守护者，文件出口给它：号只在守护者的这一次里唯一，几次守护者的记录同在一个按天滚动的文件里，
    复盘按它与号分组（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。kernel 往守护者交的那一份不带：守护者读进来以后，由文件出口写上。
    """

    def __init__(self, process: str, daemon: str | None = None) -> None:
        super().__init__()
        self._process = process
        self._daemon = daemon

    def format(self, record: logging.LogRecord) -> str:
        name, sentence, fields = _parts(record)
        # 毫秒取自 record.msecs，与终端那一行同一个数：从浮点的时刻换算会四舍五入，落在一毫秒末尾的那一条，两处就差一毫秒。
        written = datetime.fromtimestamp(int(record.created)).replace(microsecond=int(record.msecs) * 1000)
        line = {
            "time": moment(written),
            "level": record.levelname,
            "process": getattr(record, "origin", self._process),
            "event": name,
            "message": sentence,
            "logger": record.name,
            "fields": fields,
        }
        if self._daemon is not None:
            line["daemon"] = self._daemon
        if (trace := _traceback(self, record)) is not None:
            line["traceback"] = trace
        if dropped := getattr(record, "dropped", 0):
            line["dropped"] = dropped
        return json.dumps(line, ensure_ascii=False, default=str)


def record_from_json(line: str, origin: str) -> logging.LogRecord:
    """把 JSON 一行还原成记录，``origin`` 是写它的进程；丢了的条数在 ``dropped`` 上。

    解不开的一行（写到一半的）原样记成 ``log``：读的一方不因为一行坏了停下。
    """

    try:
        data = json.loads(line)
        written = datetime.fromisoformat(data["time"])
        created, msecs = written.timestamp(), written.microsecond // 1000
        level = logging.getLevelName(data["level"])
        attributes = {
            "name": data["logger"],
            "levelno": level,
            "levelname": data["level"],
            "msg": data["message"],
            "event": data["event"],
            "fields": data["fields"],
            "exc_text": data.get("traceback"),
            "dropped": data.get("dropped", 0),
        }
    except (ValueError, KeyError, TypeError):
        created = time.time()
        msecs = int(created * 1000) % 1000
        attributes = {"name": "loommux", "levelno": WARNING, "levelname": "WARNING", "msg": line, "event": None}
    record = logging.makeLogRecord({**attributes, "args": None, "origin": origin})
    # makeLogRecord 先按此刻建记录再换上字段：时间要连同毫秒一起换成写下它的那一刻。毫秒取自时间本身，不由浮点的小数部分
    # 乘出来：.633 乘出来是 632.99…，取整就差了一毫秒。
    record.created, record.msecs = created, float(msecs)
    return record
