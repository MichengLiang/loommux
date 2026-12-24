# 023 kernel 里起的子进程继承 ipykernel 设的 FORCE_COLOR 与 CLICOLOR_FORCE：管道里的机器输出带 ESC

:发现: 2026-12-09，小汤，小亮问 FORCE_COLOR 与 CLICOLOR_FORCE 为什么困扰工具时
:代码版本: ``5ca5fcf``
:性质: 缺陷
:影响: kernel 里解析子进程输出的代码拿到带 ESC 的文本（uv 的路径、tsc 的诊断、Node 库的错误消息）；工作区里已有三个项目各自代偿
:涉及: ``src/loommux/keeper/process.py:55-88``、``docs/reference/spec.rst:336-341、813``、``tests/test_logs.py:302``

## 现象与复现

守护者的环境里没有颜色变量，kernel 拉起时（``/proc/self/environ``）也没有；kernel 起来以后的 ``os.environ`` 多了六项。
在任何一个 loommux 的 kernel 里：

.. code-block:: python

   import os, pathlib
   launch = dict(x.split("=", 1) for x in pathlib.Path("/proc/self/environ").read_text().split("\0") if "=" in x)
   {k: (launch.get(k), os.environ.get(k)) for k in ("TERM", "CLICOLOR", "FORCE_COLOR", "CLICOLOR_FORCE", "PAGER", "GIT_PAGER")}

.. code-block:: text

   {'TERM': ('xterm-256color', 'xterm-color'), 'CLICOLOR': (None, '1'), 'FORCE_COLOR': (None, '1'),
    'CLICOLOR_FORCE': (None, '1'), 'PAGER': (None, 'cat'), 'GIT_PAGER': (None, 'cat')}

kernel 里经管道起的子进程（``subprocess.run(..., capture_output=True)``、plumbum、shellwork、``x = !cmd``）继承它们。
同一条命令在这份环境里、与去掉 ``FORCE_COLOR``、``CLICOLOR``、``CLICOLOR_FORCE``（并设 ``TERM=dumb``）的环境里各跑一次，
看输出里有没有 ESC（2026-12-09 实测）：

.. code-block:: text

   工具                 kernel 环境  去掉三项
   git diff           干净         干净
   uv workspace list  ESC          干净
   ruff check         ESC          干净
   rg                 干净         干净
   pytest             ESC          干净
   ls --color=auto    干净         干净
   node -e console.log({a:1})   ESC   干净
   tsc --noEmit       ESC          干净
   python -c 1/0      ESC          干净

工作区里已经撞上五次，三个项目各自代偿：kiteline#030、kiteline#070、kiteline#085（Node 子进程的环境写死 ``FORCE_COLOR=0``），
Hypermorph#162（tsc 的诊断格式随 ``FORCE_COLOR`` 变，测试改写 ``--pretty false``），benchglass#009（``uv workspace list --paths``
的路径带颜色码，成员表是空的）。

不赋值的 ``!cmd`` 不同：它跑在 pty 里。去掉那三项以后（2026-12-09 实测）：

.. code-block:: text

   !python -c "import sys; print(sys.stdout.isatty())"     → True
   !pytest（一条失败的测试）                                → 输出里有 ESC：程序自己在终端上上色
   再去掉 PAGER、GIT_PAGER：!timeout 5 git log --oneline -3 → 退出码 124，卡在 less 里

## 原因

``ipykernel/zmqshell.py`` 的 ``ZMQInteractiveShell.init_environment``（ipykernel 7.4）无条件改写 ``os.environ`` 的这六项，
注释写着为 notebook 前端：``ls`` 在 BSD 上上色、"tools that support it" 加上颜色、pexpect 上没有单键控制所以关掉分页。
它在 shell 构造时执行，早于 ``--ext`` 加载的扩展与开机文件；``IPythonKernel.shell_class`` 不是可配置的特性，关不掉
（读源码得出）。

六项其实是两个决定，理由不同：

* 分页（``PAGER``、``GIT_PAGER``）：``!cmd`` 跑在 pty 里，读的一方没有键盘，没有它们 ``git log`` 就卡住。这一组是 loommux
  也要的。
* 强制颜色（``FORCE_COLOR``、``CLICOLOR_FORCE``，连同 ``CLICOLOR``、``TERM``）：在 pty 里多余，程序看见终端自己上色；在
  管道里把机器输出写成终端的方言。loommux 的规格说"上不上色由程序自己决定"（``docs/reference/spec.rst`` 的"输出"），
  在这份环境里不成立；规格的"进程"一节说 kernel 的环境"继承守护者，另加 ``PYTHONUNBUFFERED=1``"，漏了这六项。
  loommux 0.4（``loommux-archive`` 的 ``kernel/launch.py``）删过这三项、另设 ``NO_COLOR=1``、``PY_COLORS=0``；重写以后
  这一段没有了，设计文档里没有留下取舍。

拉起以后环境里还有别的差异不能动：``MPLBACKEND``、``PYDEVD_USE_FRAME_EVAL``（ipykernel 别处设的，内联出图与调试器要），
以及开机文件有意加的变量与 ``PATH``（实测 workbench 的开机文件加了几项），所以修法不能整体还原环境。

## 修复要守住的

* kernel 里经管道起的子进程看到的 ``FORCE_COLOR``、``CLICOLOR_FORCE``、``CLICOLOR``、``TERM`` 与守护者交给这一生的相同：
  守护者那里没有，这里也没有。
* ``PAGER=cat``、``GIT_PAGER=cat`` 在：``!git log`` 不卡。
* ``!cmd`` 跑在 pty 里，程序照旧自己上色，检查器照旧画得出 pytest 的红绿。
* 开机文件里有意设的 ``FORCE_COLOR`` 留着：要颜色的在调用处说。
* ``MPLBACKEND`` 与开机文件加的别的变量不受影响。

## 采纳

:采纳: 2026-12-09，小汤

要做。设计写在 docs/explanation/output.rst 的“子进程的环境：上不上色由程序定，分页写明”，规格写在 docs/reference/spec.rst 的“kernel 进程”：kernel 里第一批扩展把颜色那四项还原成拉起时守护者交来的样子，分页那两项由 loommux 写明。记录里“六项是两个决定”的判断由 pty 与管道两组实测钉住，没有留下的疑问。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/023-kernel-color-environment.rst``）

kernel 里新加第一批扩展 ``loommux.in_kernel.environment``（``--ext`` 登记在 ``keeper/process.py``，紧跟 ``logs``）：``FORCE_COLOR``、``CLICOLOR_FORCE``、``CLICOLOR``、``TERM`` 还原成 ``/proc/self/environ`` 里守护者交来的值，那里没有就去掉；``PAGER``、``GIT_PAGER`` 写成 ``cat``。设计写进 ``docs/explanation/output.rst`` 的“子进程的环境：上不上色由程序定，分页写明”，规格写进 ``docs/reference/spec.rst`` 的“kernel 进程”。新增 ``tests/test_environment.py`` 两条（真守护者与 kernel）：宿主没有颜色变量时 kernel 里也没有、``TERM`` 同守护者、分页是 ``cat``，经管道起的 Python 回溯不带 ESC，``!cmd`` 在 pty 里照旧带颜色，重启以后同样；宿主设的 ``CLICOLOR_FORCE`` 与开机文件设的 ``FORCE_COLOR`` 照旧作数。撤掉 ``--ext`` 时两条都失败。
