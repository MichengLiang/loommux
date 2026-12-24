# 037 单元测试变慢了没有人知道：建议给 just t 加时间预算

:发现: 2026-12-13，小汤，给 touchstone 加时间预算以后
:代码版本: ``b984e98``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 新功能
:来自: touchstone
:影响: 改代码中的人：测试或产品变慢时，just t 没有提示
:涉及: ``justfile:10``、``docs/explanation/testing.rst``

## 缺的是什么

现在的单条时限只防挂住。一条一毫秒的测试变成十秒，平时的 ``just t`` 照样全绿，没有一句提示；变慢的原因若在产品里，用的人也跟着等。

touchstone 已经把“防挂住”与“预算”分成两件事（``playground/touchstone/docs/explanation/design.rst`` 的“时间：先估，再跑”），做法是：

* ``just t`` 加 ``--durations=5``，跑单元层的那一支再加 ``--fail-slow 1``（pytest-fail-slow，共享环境里已经有）：跑完再报用了多久、超了多少。
* 估计超过一秒的，把预算写在测试旁边，连同估的根据：``@pytest.mark.fail_slow("15s")``。预算要小于那条测试的时限，否则先被打断。
* 交付前的检查不判（``-p no:fail-slow``，标记在 ini 里登记）：用时随机器忙不忙而变，会时红时绿。

## 这里的现状

2026-12-13 在 ``845561d`` 前后量过，闲时单元层 348 条约 8.6 秒，中位 2 毫秒，只有一条超过一秒：
``tests/test_vendor.py::test_the_copies_are_what_the_ledger_says``，1.8 秒，都花在计算上。

把机器压到两倍满载再跑，它用了 12.4 秒，另有两条平时 0.2 秒以内的到了 1.2 与 1.6 秒。所以一秒适合当 ``just t`` 里的提醒，红了先单独重跑那一条；
60 秒的时限不必收紧。

## 采用时要守住的

* 预算只是提醒，不代替断言。请人试用时有一位把“最多等几秒”交给了预算，弄坏以后交付前的检查全绿。等多久若是答应用的人的事，写成断言，办法见
  touchstone 的《写一条测试》“估它要多久”。
* 不为了消红去放宽预算：先问它在等什么、算什么。

这是建议，取不取、什么时候做，由维护这里的人定。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/037-test-time-budget.rst``）

照来信的做法取了，设计在 ``docs/explanation/testing.rst`` 的“预算：变慢了有人知道”。

* ``just t`` 末尾列出最慢的五条；不给路径时准备或正文超过一秒就红（``--fail-slow 1 --fail-slow-setup 1``）。给路径时不用一秒判。
* 门禁（``[tool.docparts] pytest``）、``just test`` 与 ``just stress`` 写 ``-p no:fail-slow``，标记在 ini 里登记。
* 唯一超过一秒的 ``tests/test_vendor.py::test_the_copies_are_what_the_ledger_says`` 写了预算六秒：八百个副本逐个算哈希、解析导入。时限仍是 60 秒。

没有新增测试。看它失败过：临时放一条睡 1.2 秒的单元测试，``just t`` 变红，写着用了 1.2 秒、超过 1.0 秒；同一条关掉插件跑照过。
