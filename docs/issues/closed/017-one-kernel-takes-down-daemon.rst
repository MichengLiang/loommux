# 017 一台 kernel 的看护或读者抛错，沿任务组冒上去带走整个守护者（推断）

:发现: 2026-12-02，小汤，日志设计的方案评审里小枫读源码推断
:代码版本: ``0b19a7a``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 缺陷
:影响: 一台 kernel 的读者或看护抛错时，守护进程退出，全部 kernel 随之收掉（推断）
:涉及: ``src/kernel_wait/keeper/application.py``、``src/kernel_wait/keeper/supervision.py``、``src/kernel_wait/keeper/reader.py``
:复测: ``a468635`` 上复现，比推断的更容易触发：在 A 里交一格使用者代码 k.session.send(k.iopub_socket, "stream", {"name": "stdout"}, parent=k.get_parent("shell"))，守护者的读者在 contract/translator.py:66 抛 KeyError: 'text'，沿 _Listening._run → _tend → spot 的任务组冒出 anyio.run，守护进程以 1 退出，B 随之没了；终端上有 history.unrecorded（kernel 里的记录器用同一份翻译，接住了）、Hypermorph 的“应用中途退场”与 crash where=守护进程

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
* 出错留一行带回溯的日志，带上 kernel 名（:ref:`日志：发生过什么，写给看守的人与复盘的人` 的 ``crash``）。
* 守护者自己的装配出错（目录、回收器本身）怎样收场，修的时候按 :ref:`守护者与它的对象：托管、此刻、读者与监督` 推，不在这里定。

## 采纳

:采纳: 2026-12-02，小汤

要做。kernel 发来的消息是外部输入：kernel 里跑的是使用者的代码，它能往 IOPub 发任何形状的消息，所以消息形状对不对是
边界上的事，读者在收消息的那一处逐条防着，与 kernel 里记录器的 ``_guarded`` 同一个做法；Agent 那一侧由记录器用环境的话
报“没记全”（同一份翻译、同一条消息）。读者与看护里别的没想到的错，按舱壁（Nygard《Release It!》的 Bulkheads）只结束这
一台的这一生：写 ``crash``、杀掉它的进程、对象记为 ``dead`` 并写明原因，看护接着跑，restart 与 recycle 照常可用；兄弟
kernel 与守护者不受影响。设计写在 ``docs/explanation/keeper.rst`` 新的一节“一台出错，只淹这一台”；目录加 ``reader.skipped``。
记录里留给 keeper.rst 推的“守护者自己的装配（目录、回收器本身）出错怎样收场”：它们不属于某一台 kernel，没有可以只淹的舱，
照旧冒出去由入口写成 ``crash``、守护进程退出，由托管的一方决定要不要再起。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/017-one-kernel-takes-down-daemon.rst``）

两层，设计写在 docs/explanation/keeper.rst 的“一台出错，只淹这一台”。
* 边界上逐条防着：keeper/reader.py 的读者收到译不了的消息，跳过它、写 reader.skipped（带回溯），接着读；Agent 那一侧由
  kernel 里记录器那句“没记全”的环境话知道（同一份翻译、同一条消息）。
* 舱壁：读者任务组的外面（_Listening._run）与看护按每一份计划跟进的那一处（_tend 里的 follow）接住别的错，经 _end 写
  crash、SIGKILL 这一台的进程、对象记为 dead 并写明“守护者<做什么>时出错（<最里面的异常>）”；看护接着跑，restart 与
  recycle 照常。Kernel._ready 不复活同一次拉起里已经记为 dead 的一生（读者在就绪前出错、或进程在就绪前退出的时序窗口）。
新增 tests/test_isolation.py 三条：一格使用者代码发一条缺 text 的 stream 消息，守护者跳过、两台照常、Agent 读到“没记全”；
读者坏了只结束这一台、修好以后 restart 照常；看护发不出格子只结束这一台、那一格记为 lost、restart 照常。三条都核对兄弟
kernel 照常与日志里那一行。真守护进程上照复现走过：守护进程不退出，A、B 照常。
