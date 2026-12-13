# 035 MCP 会话的日志说不出对面是哪个客户端

:发现: 2026-12-13，小汤，stumbles 第一次盘点
:代码版本: ``8db9251``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 愿望
:影响: 复盘的人：新的一家客户端接进来时看不见，它的错也就没人去读
:涉及: ``src/loommux/door/mcp/sessions.py:51-54``、``src/loommux/contract/logs.py:125``

## 现象与复现

``mcp.session.opened`` 只有会话号。复盘时问“这几台 kernel 是谁在用”，日志答不了：2026-12-13 从日志往会话记录里找，12-03 到 12-13 经 MCP 的
25,611 次交格请求里，6,870 次不在 Claude Code 的归档里，挨个翻本机各家客户端的目录以后，才认出其中大半来自 dsh；还有两台（描述是
“探索 D:\\MyFile\\Code\\experiment_1 ……”与“体验与日常杂活内核……”，约 200 次请求）至今不知道是谁的。

## 原因

名字在手上，没有记。MCP 的 ``initialize`` 里 ``clientInfo`` 必填名字与版本。实测（FastMCP 3.4.13、mcp 1.30.0，经 streamable HTTP）：

* Claude Code 2.1.346 报 ``claude-code`` 与版本，子代理与主会话同一条连接；dsh 的 MCP 客户端写死 ``dsh-mcp-client``、``0.0.1``（读
  ``@deepseek-ai/dsh-mcp-client`` 的源码）。
* 工具执行时，``get_context().session.client_params.clientInfo`` 取得到，同一刻请求头里有 ``Mcp-Session-Id``。
* FastMCP 中间件的 ``on_initialize`` 里也有名字，可那一刻的 ``session_id`` 是 FastMCP 自己发的一个，与之后请求头里的会话号不同，两头接不上。

``mcp.session.opened`` 写在 ASGI 那一层（``Sessions.session``），那里看不到 ``clientInfo``；所以名字要在第一次工具调用时接上。

## 一起记：它会不会说新协议

2026-12-14 补。门换成 postcard 要等客户端都会说 MCP 2026-07-28（loommux#033、Hypermorph#181），这件事在门上看得见，眼下没有记。
实测（Claude Code 2.1.346 连今天的门，中间隔一层只看不改的 TCP 转发）：

.. code-block:: text

   POST  mcp-protocol-version: 2026-07-28  server/discover
   POST  （没有版本头）                     initialize，protocolVersion 2025-11-25，clientInfo.name claude-code

会说新协议的先以新协议试一次，不成才退回旧的；只说旧协议的一上来就是 ``initialize``（推断，没有拿这样的客户端测过）。试的那一次还没有
会话号，与后面的会话怎样接上，要做的时候定。

## 修复要守住的

* 一个 MCP 会话能从日志查到客户端的名字与版本；凭 ``mcp.default`` 已有的“会话 → kernel”，就查得到一台 kernel 是哪家在用。
* 从日志数得出，近来还有哪几家客户端没有以 2026-07-28 试过。
* 只进 ``mcp.*`` 那几条，不进每一条请求：``docs/explanation/logs.rst`` 的“记下调用方”不取的是按调用方组织日志，这里记的是连接的
  一件事实，像会话号一样。
* 客户端没有报名字时照常开会话，记空。

不需要另记 Claude Code 在 ``_meta`` 里带的 ``claudecode/toolUseId``：按格子号与交回时刻配对，正确率 99.96%
（``.aktant/stumbles/docs/design.md``）。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/035-mcp-client-name.rst``）

门在 ASGI 那一层看客户端开口的那一个请求（``src/loommux/door/mcp/sessions.py`` 的 ``ObserveSessions._first_words``）：请求体一边转交一边留一份，
``initialize`` 以 200 开始回答、头里有 ``Mcp-Session-Id`` 时，``mcp.session.opened`` 带上 ``client``、``version``、``protocol``。会话号与名字在同一个请求的
两头，不必等第一次工具调用；“原因”一节说要在第一次工具调用时接上，没有照那样做，一个工具都没调过的会话因此也记得到。

会不会说新协议，是另一条 ``mcp.protocol_tried``：客户端以 ``server/discover`` 问了一次。它没有能用的会话号（mcp 1.30 给这个 400 也发了一个，客户端不用），
与会话凭 ``client``、``version`` 对。设计写在 ``docs/explanation/logs.rst`` 的“对面是哪家客户端”。

新增 ``tests/test_logs.py`` 的 ``test_the_mcp_door_writes_who_opened_a_session_and_who_tried_another_protocol``：同一进程里两个客户端、新协议的一问、没报名字的、
读不出的请求体、守护者重启以前的会话号。真的 Claude Code 2.1.346 走过一遍，两条都记下。
