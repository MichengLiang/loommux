"""kernel 对象状态里的词与形状：看板、筛选、在场簿读它们，不必认得 Kernel 对象。

见 :ref:`在声明处说话`、:ref:`醒来那一页：一行元信息，下面原样`。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, TypedDict

from hypermorph import Description, Language, Multiline, Title, UpdateMode, ValueDescriptions, ValueTitles
from pydantic import StringConstraints

from loommux.contract.segments import Display, Segment
from loommux.contract.sideband import Expectation

# 一行、不全是空白：看板一行、开场白一句里放得下，读的人读得到一句话（:ref:`号与描述：号不变，描述可改`）。
type KernelDescription = Annotated[
    str,
    StringConstraints(pattern=r"^[^\r\n]*\S[^\r\n]*$"),
    Title("描述"),
    Description("这台 kernel 在做什么：一行；可以与别的 kernel 相同，它不参与寻址"),
]

# 取值的标题与解释是检查器、help 与远程描述里给人读的话；取值本身仍是程序照着
# 说话的那个词。
type KernelStatus = Annotated[
    Literal["starting", "idle", "busy", "restarting", "stopping", "dead", "failed"],
    ValueTitles(
        starting="启动中",
        idle="空闲",
        busy="执行中",
        restarting="重启中",
        stopping="回收中",
        dead="进程已退出",
        failed="没能启动",
    ),
    ValueDescriptions(
        starting="进程正在拉起",
        idle="可以交格子；监视可能在后台跑",
        busy="正在执行一格：从 submit 被接受起，到这一格结束",
        restarting="正在重启",
        stopping="正在回收；完成后对象离开目录",
        dead="进程自己退出了：崩溃、被杀或 os._exit",
        failed="进程没能启动，原因在“进程的问题”",
    ),
]

type CellStatus = Annotated[
    Literal["queued", "running", "ok", "error", "aborted", "lost"],
    ValueTitles(queued="排队", running="执行中", ok="成功", error="出错", aborted="中止", lost="丢失"),
    ValueDescriptions(
        queued="已接受，kernel 还没开始执行",
        aborted="kernel 的回执说它没有执行这一格",
        lost="进程重启或退出时这一格还没结束",
    ),
]

type WatchStatus = Annotated[
    Literal["running", "ok", "error", "cancelled", "lost"],
    ValueTitles(running="运行中", ok="成功", error="出错", cancelled="已取消", lost="丢失"),
    ValueDescriptions(
        running="在 kernel 的事件循环上跑",
        cancelled="被 cancel() 取消",
        lost="进程重启或退出时还在运行",
    ),
]

type WatchName = Annotated[str, Title("名字")]

type WatchKind = Annotated[
    Literal["plain", "appointment", "service"],
    ValueTitles(plain="普通", appointment="带约定", service="服务"),
    ValueDescriptions(
        plain="此刻就等：登记它的那一格等它；那一格结束时它还在跑，过了那一页就是待处理",
        appointment="此刻不等，约好什么时候再看：到点还在跑就是待处理",
        service="不会自己结束的东西：不成为待处理，按格数巡检",
    ),
]

# 一格的输出：一串分段，字与图按先后（:ref:`存：一串分段`）。追加声明挂在字那一支上：末段是字时接着长推导成那一段的追加，
# 新一段推导成列表的追加，观察者都只收新长出来的一截。contract 不认识 Hypermorph，注解在这里包上。
type Output = Annotated[list[Annotated[str, UpdateMode("append"), Language("ansi")] | Display], UpdateMode("append")]

type Moved = Annotated[
    datetime | None,
    Title("最近一次动静"),
    Description("它等着的事最近一次动了的时刻：它等的命令吐了字，它等的别的 kernel 在往前走。自己的输出不记在这里；没有时为空"),
]


_ASLEEP = "从开始到结束（还在跑的到此刻）之间，电脑睡着的秒数，没睡过是 0。干活的时间是两个时刻之差减去它"


def wall_clock() -> datetime:
    """此刻的墙上时间，带本地时区。最后操作与看板的读数用同一个钟（:ref:`最后操作与回收`）。"""

    return datetime.now().astimezone()


class Word(TypedDict):
    """一句环境的话，寄来的信也是。没读过的是号大于 kernel 对象上 ``heard`` 的那些（:ref:`有话到了：第三个先回来的条件`）。"""

    number: Annotated[int, Title("第几句"), Description("这个 kernel 对象数的，重启不归零；中间可以跳号")]
    text: Annotated[str, Multiline(), Title("话")]
    wakes: Annotated[bool, Title("叫醒"), Description("没读过时，叫醒正等着这台 kernel 的人；说话的一方没说就是叫")]


class Cell(TypedDict):
    ticket: Annotated[str, Title("票号")]
    number: Annotated[int | None, Title("格子号"), Description("In[n] 的 n：IPython 在这一生里数的，开始执行时记下；一眼没有")]
    source: Annotated[str, Title("代码"), Language("python")]
    status: Annotated[CellStatus, Title("状态")]
    error: Annotated[str | None, Title("错误")]
    full_output: Annotated[
        bool,
        Title("完整输出"),
        Description("交的时候说了要一次读完：醒来的那一页整段交付它的输出，不受 8,192 token 的上限"),
    ]
    expectation: Annotated[
        Expectation | None,
        Title("预估"),
        Description(
            "交的时候说的预估：预计多久做完、健康时最长安静多久（秒）；发 execute_request 时写进 metadata，kernel 里等着的代码跟着它。没说时为空，一眼也为空"
        ),
    ]
    # 时刻取自 kernel 打在消息头里的 date；耗时由它们减去睡着的算（contract/clocks.py 的 worked）。
    started: Annotated[datetime | None, Title("开始"), Description("kernel 开始执行这一格的时刻；还没开始、没有执行时为空")]
    finished: Annotated[datetime | None, Title("结束"), Description("kernel 结束这一格的时刻；丢了时是守护者记下它丢了的那一刻")]
    asleep: Annotated[float, Title("睡着的秒数"), Description(_ASLEEP)]
    owed: Annotated[
        bool,
        Title("欠着一页"),
        Description("等它的人在它跑完以前先走了，跑完的那一页还没有画过"),
    ]
    moved: Moved


class Watch(TypedDict):
    status: Annotated[WatchStatus, Title("状态")]
    # 监视的输出与最近一格的一样只在末尾长：声明追加，嵌在 watches 里也只交新长出来的一段。
    output: Annotated[Output, Title("输出")]
    error: Annotated[str | None, Title("错误")]
    ticket: Annotated[
        str | None,
        Title("登记它的格子"),
        Description("登记它的那一格的票号；开机文件里登记的、认不出的为空。cell 只等这一格登记的监视，不认名字下旧的那一个"),
    ]
    full_output: Annotated[
        bool,
        Title("完整输出"),
        Description("登记时说了要一次读完：醒来的那一页整段交付它的输出，不受 8,192 token 的上限"),
    ]
    started: Annotated[
        datetime | None,
        Title("开始"),
        Description("这件事开始的时刻：登记的那一刻；登记以前就在跑的，照登记时说的已经跑了几秒往前推"),
    ]
    finished: Annotated[datetime | None, Title("结束"), Description("结束的时刻；还在运行时为空，丢了时是守护者记下它丢了的那一刻")]
    asleep: Annotated[float, Title("睡着的秒数"), Description(_ASLEEP)]
    kind: Annotated[WatchKind, Title("等不等")]
    remind: Annotated[
        datetime | None,
        Title("约好的时刻"),
        Description(
            "过了这一刻还在跑就是待处理，每一页都亮 ⏰。带约定的是登记或改约的时刻加上秒数；普通的是登记它的那一格结束的时刻；服务没有"
        ),
    ]
    belongs: Annotated[
        str | None,
        Title("结局归哪一格"),
        Description("它结束时正在跑的那一格；没有格子在跑时结束的，归交进来的下一格。自己结束的，信送到那一格的那一页上"),
    ]
    delivered: Annotated[
        bool,
        Title("结局已送到"),
        Description("它的结局已经画在某一页上（等它的那次调用醒来时画的）：信不再送"),
    ]
    reminded_by: Annotated[
        str | None,
        Title("改约它的格子"),
        Description("最近一次改约它的那一格的票号；一眼里改的、没改过的为空。那一格的那一页上不亮 ⏰：那一格刚把它交代过"),
    ]
    cancelling: Annotated[
        bool,
        Title("已请求取消"),
        Description("有人请求取消它，取消还没落地：请求一发出就算处理过，不再亮 ⏰"),
    ]
    moved: Moved


class HistoryCell(TypedDict):
    """这一生的历史里的一格：哪一格，成没成，什么时候。没有经守护者交的格子认不出票号，其余也为空。"""

    number: Annotated[int, Title("格子号"), Description("In[n] 的 n")]
    ticket: Annotated[str | None, Title("票号"), Description("这一格的票号；认不出时为空")]
    status: Annotated[CellStatus | None, Title("状态")]
    started: Annotated[datetime | None, Title("开始"), Description("kernel 开始执行这一格的时刻")]
    finished: Annotated[datetime | None, Title("结束"), Description("kernel 结束这一格的时刻；还在跑时为空")]
    asleep: Annotated[float | None, Title("睡着的秒数"), Description(f"{_ASLEEP}；认不出票号的格子为空")]


class Line(HistoryCell):
    """目录里的一行：一格，不带输出。"""

    head: Annotated[str, Title("代码的第一行"), Description("格子头以后第一行有字的，至多 120 个字；没有这样的一行时是空的")]


class Entry(HistoryCell):
    """历史里的一格，连同它的输入、完整输出，与画出醒来那一页要的其余几样。"""

    source: Annotated[str, Title("代码"), Language("python")]
    error: Annotated[str | None, Title("错误")]
    full_output: Annotated[bool | None, Title("完整输出"), Description("交的时候说了要一次读完；认不出票号的格子为空")]
    notices: Annotated[list[Word] | None, Title("环境的话"), Description("环境在这一格说的话；认不出票号的格子为空")]
    output: Annotated[
        list[Segment] | None,
        Title("输出"),
        Description("完整输出，一串分段；还没写进历史时为空：这一格正在跑，或进程死在这一格"),
    ]
