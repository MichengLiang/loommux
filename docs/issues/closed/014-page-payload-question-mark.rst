# 014 在 kernel-wait 的格子与一眼里，obj? 的说明交不到那一页

:发现: 2026-12-02，kernel-wait 说明打磨，伙伴小岚的读者实测问到 ?，小汤复现
:代码版本: ``77c3d1c``
:性质: 缺陷
:影响: 经 MCP、命令行与 IPython 句柄的读者用 ? 反射拿到空的一页；说明里“细节在对象上：watches?”的导航断了
:涉及: ``src/kernel_wait/in_kernel/``、``src/kernel_wait/contract/translator.py``

## 现象与复现

在 kernel-wait 的 kernel 里交 ``obj?``（或 ``obj??``），醒来那一页上什么都没有；``help(obj)`` 照常。2026-12-02 实测，
临时端口上的守护进程（Hypermorph 取 HEAD），命令行：

.. code-block:: text

   $ kernel-wait --url … cell probe --source 'watches?'
   In [1] · 19 ms
   $ kernel-wait --url … cell probe --source 'Outputs?'
   In [3] · 4 ms
   $ kernel-wait --url … look probe --source 'watches?'
   看一眼 · 3 ms
   $ kernel-wait --url … cell probe --source 'help(Kernels)'
   In [2] · 4 ms:
   Help on Kernels in module kernel_wait.in_kernel.kernels object:
   …

说明（包的 docstring、``cell`` 的用法）把导航写成“细节在对象上：``watches?``、``Outputs?``”，经 MCP 与命令行的 Agent 照着
写，拿到的是空的一页（读者实测里伙伴也读到这条导航，问 ``look`` 认不认 ``?``）。

## 原因

``?``、``??`` 由 IPython 的 ``show_in_pager`` 钩子交出。ipykernel 把它写成 ``execute_reply`` 的 ``payload``（``source`` 为
``page``，``data`` 是 mimebundle），不经 IOPub：Jupyter 的前端把它放进 pager。kernel-wait 的翻译器在 shell 通道上读
``execute_reply`` 只取 ``status``（``contract/translator.py`` 的 ``shell``）；kernel 里的记录器只记 IOPub 上的输出。所以它
哪里都不在：不在 kernel 对象上，不在这一生的历史里，``Outputs`` 也读不到。（原因实测：翻译器与记录器的源码；ipykernel 的
写法是推断自它的文档与 Jupyter 前端的行为，修的时候在 kernel 里核一次。）

## 修复要守住的

* 人在 IPython 前敲 ``obj?`` 看得到说明；经 kernel-wait 交的格子与一眼里 ``obj?``、``obj??`` 的说明进那一格或那一眼的输出，
  醒来那一页、这一生的历史、``Outputs[n]`` 与页面看到的是同一份（一样事实只记一处：在 kernel 里变成普通的输出流）。
* 交出 ``text/plain`` 那一份；与同一格里别的输出按先后排。
* 不弹交互的分页：Agent 没有键盘，分页提示等不到回答。
* 一眼里的 ``?`` 归一眼，不混进前台那一格。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/014-page-payload-question-mark.rst``）

kernel 里新加扩展 ``kernel_wait.in_kernel.pager``（``--ext`` 登记在 ``keeper/process.py``，排在 ``history`` 之前）：以优先级 10
装一个 ``show_in_pager`` 钩子，压过 ipykernel 优先级 99 的 payload 那一个，把说明的 ``text/plain`` 直接打印到标准输出，不分页、不等
回答。说明于是是那一格或那一眼的输出：醒来那一页、这一生的历史与 ``Outputs[n]`` 读到同一份。设计写在
:ref:`存：一串分段` 末段与“考虑过、因何不取”最后一条；规格的“kernel 里”与“kernel 进程”的参数表补上它（顺带补上漏写的 ``figures``）。

新增 ``tests/test_pager.py`` 两条（真守护者与 kernel）：一格里 ``described?`` 的那一页有 docstring、``described??`` 有源码，
``Outputs[2]``、``Outputs[3]`` 里也有；一眼里 ``described?`` 交到这一眼，前台那一格的输出没有它。反向验证：拿掉 ``--ext`` 那一行，
两条都失败。
