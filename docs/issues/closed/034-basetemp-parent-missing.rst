# 034 新检出里 just t、just test 报 FileNotFoundError：--basetemp 的上一级 tmp/ 没有人建

:发现: 2026-12-13，小汤，审核 touchstone 时
:代码版本: ``1bf4bf7``
:性质: 缺陷
:来自: touchstone
:影响: 在新检出里干活的人：第一次 just t 就有 26 条报错，带路径时整场跑不起来
:涉及: ``justfile:15-26``

## 现象与复现

``git archive HEAD`` 导出一份，没有 ``tmp/``，用工作区的环境跑 ``justfile`` 里的同一条命令（2026-12-13 实测）：

.. code-block:: console

   $ python -m pytest --basetemp=tmp/pytest-t -m "not integration and not e2e" tests
   316 passed, 163 deselected, 26 errors
   $ python -m pytest --basetemp=tmp/pytest-t -n 8 --dist worksteal tests/test_board.py
   INTERNALERROR> FileNotFoundError: [Errno 2] No such file or directory: '…/tmp/pytest-t'

26 条报错都是 ``FileNotFoundError``，落在用到 ``tmp_path`` 的测试上；带 ``-n 8`` 时整场跑不起来。先 ``mkdir -p tmp``，同样的单元层
342 条全过。``test`` 与 ``stress`` 的写法相同，没有单独跑。

## 原因

pytest 只建 ``--basetemp`` 的最后一级，上一级 ``tmp/`` 不在就报错；``tmp/`` 在 ``.gitignore`` 里，新检出没有它。
谁的机器上跑过别的、留下过 ``tmp/``，就看不见这件事。touchstone 的 ``just t`` 照这里的写法写，审核时在干净检出里撞上的。

## 修复要守住的

* 没有 ``tmp/`` 的检出里，``just t``、``just t <路径>``、``just test``、``just stress`` 都跑得起来。
* 临时目录仍在项目的 ``tmp/`` 下。

touchstone 的修法是在配方里先 ``mkdir -p tmp``（workbench 的提交 ``5d44ce689``）。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/034-basetemp-parent-missing.rst``）

``justfile`` 加私有配方 ``_tmp``（``mkdir -p tmp``），``t``、``test``、``stress`` 依赖它，原因只写在它上面一处。没有每条配方各写一行 ``mkdir``：
原因要抄几遍，加一条配方时容易忘。``check`` 不依赖它：docparts check 不经这几条。

寄信时没单独跑的 ``test`` 与 ``stress``，2026-12-13 在没改的代码上补跑过：都以 ``INTERNALERROR``、同一个 ``FileNotFoundError`` 退出 3。修好以后，
在导出的副本里每条命令之前都删掉 ``tmp/`` 再跑真的 just：``just t`` 348 条、``just t tests/test_board.py`` 17 条、``just test -k board`` 与
``just stress -k board`` 各 21 条，全过。没有加测试：坏的是配方，不经 just 的测试碰不到它。
