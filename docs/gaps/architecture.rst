# 代码组织：按进程分包的设计与平铺的代码之差

:代码版本: ``c01a834``
:勘察: 2026-12-01，小汤，架构整理一轮立下设计以后
:对照: ``docs/explanation/architecture.rst``、``src/kernel_wait``、``pyproject.toml``、``docs/reference/spec.rst``

从 ``docs/explanation/architecture.rst`` 出发，对照 ``src/kernel_wait`` 的每个模块与 ``pyproject.toml``、``docs/reference/spec.rst``；
页面工程（``src/kernel_wait/web``）没有看。伙伴小岚在项目副本上把设计的组织搭过一遍（原有测试全过，import-linter 合同全部守住），
下面的实测多出自那一次。

## 模块平铺在包根

:设计: ``docs/explanation/architecture.rst`` ``推出的形状``
:涉及: ``src/kernel_wait``

27 个模块平铺在 ``src/kernel_wait`` 一层；设计是根上只留公开名字的目录、``__main__``、``cli`` 与 ``serving``，其余分进
``contract``、``keeper``、``observer``、``door``、``in_kernel``。模块路径写在 ``process.py`` 的 ``--ext`` 清单、测试里写成字符串的模块名
（``tests/test_lifeline.py``、``tests/test_kernels.py``）、``pyproject.toml`` 按文件名写的 ruff 豁免、spec 与 api、reading 的 ``auto*``
里（实测：挪位以后 ``docparts reading`` 报找不到 ``kernel_wait.waiting.cell``）。异常与类的线上标识含模块名，``oneshot.json`` 的
四个契约哈希随之改变（实测）。

## 约定散在各处

:设计: ``docs/explanation/architecture.rst`` ``推出的形状``
:涉及: ``src/kernel_wait/reader.py``, ``src/kernel_wait/history.py:29``, ``src/kernel_wait/kernels.py:94``, ``src/kernel_wait/header.py``, ``src/kernel_wait/sideband.py``

``Translator`` 与 ``pump`` 同住 ``reader.py``，``reader.py`` 顶层导入 jupyter_client 的通道：kernel 里的记录器（``history.py:29``）为一条
翻译规则把守护者的读者模块带进 kernel 开机。守护者对外的公开错误住在守护者的实现里（``application.py``、``selection.py``、
``presence.py``、``kernel.py``）：kernel 里的 ``Kernels`` 为还原远端的拒绝在函数里导入 ``application``（``kernels.py:94``）。
``header.py`` 与 ``sideband.py`` 各混着约定与它们在 kernel 里执行的那一半（化掉格子头的扩展；``send``、``notify``、``speaker``）。
``kernels.py:86`` 把对象身份写成字面的 ``"daemon"``，没用 ``names.DAEMON_ID``。

## 守护者认识门

:设计: ``docs/explanation/architecture.rst`` ``推出的形状``
:涉及: ``src/kernel_wait/application.py:58-59``

``application.py`` 在 ``TYPE_CHECKING`` 里导入 ``McpDoor``，作 ``daemon(mcp=…)`` 的类型；设计是守护者不认识门，这个参数收守护者
自己声明的协议。

## 两扇门互相导入

:设计: ``docs/explanation/architecture.rst`` ``推出的形状``
:涉及: ``src/kernel_wait/http.py:32-33``, ``src/kernel_wait/mcp.py:35``

``mcp.py`` 从 ``http.py`` 取 ``find_kernel`` 与 ``NoKernelError``，``http.py`` 在 ``TYPE_CHECKING`` 里认 ``McpDoor``：按名字找一台 kernel
是两扇门共用的东西，住在其中一扇里。

## kernel 对象的取值类型与对象同文件

:设计: ``docs/explanation/architecture.rst`` ``推出的形状``
:涉及: ``src/kernel_wait/kernel.py``, ``src/kernel_wait/selection.py``, ``src/kernel_wait/presence.py``, ``src/kernel_wait/board.py``, ``src/kernel_wait/recycling.py``

筛选、在场簿、看板与回收器为几个类型别名、TypedDict、``wall_clock`` 导入整个 ``kernel.py``，连带 IPython 的 ``HistoryAccessor``。
实测新进程导入 ``selection``：94 ms；类型分出去以后 27 ms。

## 一个文件回答几个问题

:设计: ``docs/explanation/architecture.rst`` ``推出的形状``
:涉及: ``src/kernel_wait/application.py``, ``src/kernel_wait/waiting.py``, ``src/kernel_wait/mcp.py``, ``src/kernel_wait/kernel.py``

``application.py`` 里是守护者的装配、daemon 对象、每个 kernel 的监督与看板读数的来源四块；``waiting.py`` 里是等、唤醒条件与醒来那一页
的画法；``mcp.py`` 里会话登记（``_caller``、``_settle`` 被工具表经门对象调用）与工具表同处；``kernel.py`` 里环境的话的账
（``_Said``、``_hear``、``_speaker``、``_report``）与 kernel 对象同处。

## 公开名字写了三遍

:设计: ``docs/explanation/architecture.rst`` ``推出的形状``
:涉及: ``src/kernel_wait/__init__.py``

``_HOMES``、``__all__`` 与 ``TYPE_CHECKING`` 里各写一遍公开名字；设计是名字只写在 ``__init__.pyi`` 存根里，``lazy_loader`` 按它加载。
``lazy-loader`` 今天只是经 Hypermorph 间接装上的，kernel-wait 自己没有声明它。

## 方向没有合同守着

:设计: ``docs/explanation/architecture.rst`` ``由什么守着``
:涉及: ``pyproject.toml``, ``src/kernel_wait/process.py``

``pyproject.toml`` 没有 ``[tool.importlinter]``，门禁里没有跑 ``lint-imports`` 的测试；``--ext`` 清单与定义了 ``load_ipython_extension``
的模块对不对得上，没有测试核对。开机加载的边界只有命令行与 ``Kernels`` 各一条（``tests/test_cli.py``、``tests/test_kernels.py``），
没有一张按入口的表。

## 一条断言随文件挪位悄悄失效

:涉及: ``tests/test_watches.py:20``

断言写的是回溯里没有字面的 ``"kernel_wait/watches.py"``：文件挪进包里以后它永远成立。小岚实测故意让监视泄漏自己的那一帧，旧断言照样通过，
换成模块的真实路径才抓到。

## spec 里手写的文件清单

:设计: ``docs/explanation/architecture.rst`` ``每个文件归哪里，不手写清单``
:涉及: ``docs/reference/spec.rst:1102-1166``

spec 的“文件”一节逐个列文件与职责，没有检查守着，已经过时：说 ``process.py`` 读 cgroup，读数的函数实际在 ``application.py``。
