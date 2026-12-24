# 068 拉起一台 kernel 偶尔等满 30 秒还没就绪，日志说不出卡在哪一步

:发现: 2026-12-24，小汤，loommux#067 全跑测试时撞见
:代码版本: ``8366974``
:性质: 缺陷
:影响: 使用者：偶尔白等半分钟，那台 kernel 以“没能启动”结束；维护者：不知道从哪里查起
:涉及: ``src/loommux/keeper/process.py:248-292``
:相关: ``loommux#060 重启时读到上一生剩下的回答``

## 现象与复现

2026-12-24 20:54，8 个 worker 全跑 tests/keeper 等八家时红过一次：``tests/keeper/test_isolation.py::test_a_recycling_that_breaks_takes_nobody_along[once]``
的第一台 ``hosted.kernel("a")`` 等了 30 秒仍是 ``starting``，``pid`` 是空的，``error`` 也是空的。日志只有 ``申请``、``拉起``（``supervision.py`` 在 ``start()``
做完以后写）、``收尾``、``回收``。这是这台守护者的第一生，不是重启。

没有稳定的复现：同三个文件在那棵树与 ``e97ee3e`` 上各跑六轮，全量 ``just check`` 再跑一遍，都绿。日常的守护者里，2026-12-24 前拉起 392 次，379 次在一秒以内
（loommux#067 的弄坏那一轮数的）。12-03 至 24 日的守护者日志里拉起 1,570 次，``kernel.launch_failed`` 4 次，
字段里只有是哪一台、第几次拉起，没有原因，分不出里面有没有这一种。

## 原因

还不知道。``keeper/process.py`` 的 ``_ready`` 依次做三件，各自能等满 ``READY_SECONDS``：``wait_for_ready``、在 control 上申请子壳、在 control 上问 ``kernel_info``；
没等到时只说没就绪，不说走到了哪一件。像 loommux#060 的后半截（子壳申请早于 ipykernel 备好 ``ShellChannelThread.manager``，kernel 里断言失败、没有回答），
可那一次凭的是上一生剩下的回答，第一生没有；那次 pytest 的输出里也没有 kernel 那句断言。是推断，没有证据。

## 修复要守住的

* 等不到时，说得出走到了哪一件、各花了多久（``kernel.launch_failed`` 里也有），kernel 自己的标准错误末尾几行也在：下一次撞上，不用复现就知道往哪里查。先做这一步，再谈修。
* 平常的拉起不多花什么。
