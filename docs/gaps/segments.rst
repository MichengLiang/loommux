# 看图：输出是一串分段，设计与代码之差

:代码版本: ``959763b``
:勘察: 2026-12-02，小汤，看图一轮设计提交以后
:对照: ``docs/explanation/output.rst``、``src/kernel_wait/``、``story/journey.py``、``tests/``、``docs/reference/spec.rst``

从 ``docs/explanation/output.rst``（提交 959763b）出发，对照输出经过的每一层：契约、翻译器、kernel 对象、历史库与 ``Outputs``、醒来那一页、
门、页面与规格。方案评审（``tmp/小禾-753057ac-2/回信.md``）列出的会断之处逐个核对过位置。``#013``（看一眼抢图）另有问题记录，不在这里。

## 规格与操作指南还是字符串的说法

:设计: ``docs/explanation/output.rst`` ``存：一串分段``
:涉及: ``docs/reference/spec.rst``, ``docs/how-to/look-and-history.rst``, ``docs/how-to/mcp.rst``

规格的 kernel 对象状态、历史、读者的翻译、醒来那一页、``Outputs`` 与 MCP 门几节仍按字符串写，其中历史一节写着
``output || excluded.output``（读文档）。操作指南没讲怎样经 MCP 看图、怎样用 ``Outputs.raw`` 取回一张图。
