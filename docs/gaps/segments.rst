# 看图：输出是一串分段，设计与代码之差

:代码版本: ``959763b``
:勘察: 2026-12-02，小汤，看图一轮设计提交以后
:对照: ``docs/explanation/output.rst``、``src/kernel_wait/``、``story/journey.py``、``tests/``、``docs/reference/spec.rst``

从 ``docs/explanation/output.rst``（提交 959763b）出发，对照输出经过的每一层：契约、翻译器、kernel 对象、历史库与 ``Outputs``、醒来那一页、
门、页面与规格。方案评审（``tmp/小禾-753057ac-2/回信.md``）列出的会断之处逐个核对过位置。``#013``（看一眼抢图）另有问题记录，不在这里。

## 分段的类型与四条规则不在 contract

:设计: ``docs/explanation/output.rst`` ``存：一串分段``
:涉及: ``src/kernel_wait/contract/events.py``

``contract`` 里没有 ``Display`` 与 ``Segment``，也没有设计说的四条规则：并进一串、派生终端原文、按模态归块、挑位图。``CellOutput`` 与
``WatchOutput`` 的载荷是 ``str``（读代码）。

## 翻译器只取 text/plain，图在第一步丢了

:设计: ``docs/explanation/output.rst`` ``存：一串分段``
:涉及: ``src/kernel_wait/contract/translator.py:67-78``, ``tests/test_reader.py:133-134``
:依赖: 分段的类型与四条规则不在 contract

带位图的展示只留 ``text/plain`` 加换行；只有 ``image/png`` 的 bundle 整个丢掉，测试钉着“只有图的展示什么都不留”（读代码，方案评审实测）。

## kernel 对象的输出是一个字符串

:设计: ``docs/explanation/output.rst`` ``存：一串分段``
:涉及: ``src/kernel_wait/keeper/kernel.py:65-70``, ``src/kernel_wait/keeper/kernel.py:341-390``, ``src/kernel_wait/keeper/kernel.py:409-418``, ``src/kernel_wait/keeper/state.py``
:依赖: 分段的类型与四条规则不在 contract

``output``、``glance_output`` 与 ``Watch.output`` 是 ``str``，带 ``UpdateMode("append")`` 与 ``Language("ansi")``；``submit``、``look``、
就绪与监视登记处以 ``""`` 清空；``Entry.output`` 是 ``str | None``。设计要的是 ``list[str | Display]``，注解包在字符串那一支上。方案评审
实测：列表下换格清空推导成逐项 ``remove``（6000 项 6000 个操作），同名监视覆盖也一样。

## 历史库存字符串，迟到的靠 SQL 拼接

:设计: ``docs/explanation/output.rst`` ``回看：Outputs``
:涉及: ``src/kernel_wait/in_kernel/history.py:220-262``, ``src/kernel_wait/keeper/kernel.py:188-207``
:依赖: 分段的类型与四条规则不在 contract

记录器攒的是 ``list[str]``，写库用 ``output || excluded.output``；``_answer`` 把库里的与手上的用字符串相接；``Kernel.history`` 把那一列原样
交出（读代码）。设计要 JSON 的一串分段，迟到的读回那一行接上再写回，``NULL`` 与空的一串分开。

## Outputs.raw 交回字符串

:设计: ``docs/explanation/output.rst`` ``回看：Outputs``
:涉及: ``src/kernel_wait/in_kernel/history.py:60-110``
:依赖: 历史库存字符串，迟到的靠 SQL 拼接

``Outputs.raw(n)`` 是带转义码的字符串，``Outputs[n]`` 是它剥出来的字（读代码）。设计要 ``raw`` 交回 ``str | RichOutput`` 的一串，
``[n]`` 是终端那一页的取法。

## 醒来那一页与交付只认字符串

:设计: ``docs/explanation/output.rst`` ``取：各扇门各取所需``
:涉及: ``src/kernel_wait/observer/page.py``, ``src/kernel_wait/contract/delivery.py:95-139``, ``src/kernel_wait/observer/conditions.py:130-150``
:依赖: kernel 对象的输出是一个字符串

``Wakeup.output`` 直接取状态上的字符串；没有 ``Wakeup.parts``，没有按块的取法，也没有 ``_ipython_display_``；``_recalled`` 用
``entry["output"] or ""``；提示语不说有几张图，也不指向 ``Outputs.raw(n)``（读代码）。

## 醒来条件拿 in 查状态上的输出

:设计: ``docs/explanation/output.rst`` ``取：各扇门各取所需``
:涉及: ``story/journey.py``, ``tests/test_look.py``, ``tests/test_outputs.py``, ``tests/test_history_outputs.py``, ``tests/test_history_command.py``, ``tests/test_interrupt.py``, ``src/kernel_wait/__init__.pyi``
:依赖: kernel 对象的输出是一个字符串

旅程与十几条测试的唤醒条件写 ``"x" in state["output"]``、``.count("\n")``、``.strip()``；输出成了列表以后，``in`` 恒为 False 而不报错，
一直等到闹钟（方案评审实测）。包根没有公开的“把状态上的一串派生成终端原文”的函数（读代码）。

## MCP 门只交一段文字

:设计: ``docs/explanation/output.rst`` ``取：各扇门各取所需``
:涉及: ``src/kernel_wait/door/mcp/tools.py``, ``tests/test_mcp.py``
:依赖: 醒来那一页与交付只认字符串

``cell``、``look``、``wait`` 返回 ``repr(Wakeup)``，注解 ``-> str``（FastMCP 因此另带一份 ``structuredContent``）；``_INSTRUCTIONS`` 与
工具说明没提图；测试只拼 ``.text``（读代码，方案评审实测 FastMCP 3.4.7）。

## 页面画不出图

:设计: ``docs/explanation/output.rst`` ``取：各扇门各取所需``
:涉及: ``src/kernel_wait/web/src/biz/kernel.ts:29-38``, ``src/kernel_wait/web/src/biz/cell-block.tsx``, ``src/kernel_wait/web/src/biz/original.tsx``, ``src/kernel_wait/web/src/biz/watch-list.tsx``, ``src/kernel_wait/web/src/biz/cell-history.tsx``, ``src/kernel_wait/web/e2e/history.spec.ts``
:依赖: kernel 对象的输出是一个字符串

页面的类型手写成 ``string``；``outputOf``、``byTicket``、``bySlot`` 用 ``typeof … === 'string'`` 兜底，输出成了列表会静默画空；
``watch-list.tsx`` 把输出交给终端组件；``EntryOutput`` 以 ``=== ''`` 判空、按行截尾；浏览器测试的模拟数据是字符串（方案评审读码）。

## 规格与操作指南还是字符串的说法

:设计: ``docs/explanation/output.rst`` ``存：一串分段``
:涉及: ``docs/reference/spec.rst``, ``docs/how-to/look-and-history.rst``, ``docs/how-to/mcp.rst``
:依赖: MCP 门只交一段文字

规格的 kernel 对象状态、历史、读者的翻译、醒来那一页、``Outputs`` 与 MCP 门几节仍按字符串写，其中历史一节写着
``output || excluded.output``（读文档）。操作指南没讲怎样经 MCP 看图、怎样用 ``Outputs.raw`` 取回一张图。
