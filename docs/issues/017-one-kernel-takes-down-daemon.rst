# 017 一台 kernel 的看护或读者抛错，沿任务组冒上去带走整个守护者（推断）

:发现: 2026-12-02，小汤，日志设计的方案评审里小枫读源码推断
:代码版本: ``e725376``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:影响: 一台 kernel 的读者或看护抛错时，守护进程退出，全部 kernel 随之收掉（推断）
:涉及: ``src/kernel_wait/keeper/application.py``、``src/kernel_wait/keeper/supervision.py``、``src/kernel_wait/keeper/reader.py``

## 现象与复现

还没有复现。2026-12-02 日志设计的方案评审里，伙伴小枫读源码推出：每台 kernel 的看护（``keeper/supervision.py`` 的 ``_tend``）、
读者（``_Listening._run`` 里的 ``pump``，``keeper/reader.py``）、自动回收（``recycle_idle``）与看板的读数来源都是守护者装配处任务组里的
任务（``keeper/application.py`` 的 ``tasks.start_soon``），它们没有 ``except``。任何一个抛错，任务组取消全部兄弟，异常冒出守护者，
整个守护进程退出，Hypermorph 打一行 ERROR（``hypermorph/http/server.py`` 应用中途退场那一处）。一台 kernel 的读者译错一条消息，
就带走全部 kernel。

复现要做的：在临时守护者上让一台 kernel 的读者抛错（例如测试里给 ``Translator`` 打桩，第一条 iopub 消息抛 ``RuntimeError``），
看守护进程是否退出、别的 kernel 是否一起被收掉。

## 原因

推断，没有单独测过：见上。

## 修复要守住的

* 一台 kernel 的看护或读者出错，只影响这一台：它的对象写明出了什么事（``error``），别的 kernel 照常。
* 出错留一行带回溯的日志，带上 kernel 名（:doc:`/explanation/logs` 的 ``crash``）。
* 守护者自己的装配出错（目录、回收器本身）怎样收场，修的时候按 :doc:`/explanation/keeper` 推，不在这里定。
