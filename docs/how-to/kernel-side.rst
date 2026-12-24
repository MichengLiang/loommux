# kernel 里：监视、环境的话与别的 kernel

## 把一段文字原样当作一个值：heredoc

补丁、脚本、要写进文件的内容，写 ``<<名字``，正文从下一行起，到单独一行的同一个名字为止。手感同 Ruby 的 heredoc：它是一个普通的 ``str``，
表达式里该写一个值的地方都能写，引号与反斜杠都不用转义。``<<名字`` 所在的那一行是一句写完的 Python，``<<名字`` 只占其中一个值的位置，
正文与收尾跟在这一句下面，再往下接着写 Python：

.. code-block:: text

   信 = <<TPL.replace("{名}", "小亮")
   你好，{名}
   TPL
   (project / "greet.py").write_text(<<PY)
   def hi(name):
       return f"你好 {name}\n"
   PY
   done = shellwork.run(<<BASH, cwd=project)
   for f in *.py; do wc -l "$f"; done
   BASH
   done.ok

名字自己起，挑一个正文里不会独占一行的。收尾顶格写，正文一字不动；写在 ``for``、``if`` 里时，收尾与开头那一行对齐，正文去掉同样的
缩进，没有 Ruby 的 ``<<-`` 与 ``<<~``。正文从不展开，加不加引号都一样，要替换接 ``.format()`` 或 ``.replace()``。只在格子与 ``.ipy`` 里有，
``.py`` 文件里不能这样写。

## 登记监视

kernel 的命名空间里有 ``watches``：

.. code-block:: python

   watches.start("pipeline", pipeline.run())
   watches.start("ready", pipeline.ready.wait())
   watches.start("eval", evaluate(), full_output=True);   # 等它的人醒来时，那一页整段交付它的输出
   watches["ready"].cancel()                    # 格子与看一眼里都可以
   watches                                      # 各监视的名字与状态

登记的那一行若是格子的最后一行，末尾写分号：``watches.start`` 交回 ``Watch``，IPython 照常把它显示成这一格的输出，而监视的
状态在等它的那一页上另有一段。

监视作为 kernel 事件循环上的任务运行：格子登记完它就结束，等它的一方在 kernel 之外等（交那一格的 ``cell`` 等它登记的，
或之后 ``wait`` 点名）。它打印的、展示的与不为 None 的返回值进它自己的输出，与格子的分开。长时间的同步工作放进线程或
子进程：同步阻塞会占住事件循环，所有监视随之停住。

### 外部命令交给 shellwork

测试、构建、训练、开发服务器这类外部命令交给 shellwork（教程在 ``projects/shellwork/IPYTHON.md``）。作业超出等待、放到后台
或是服务时，它自己登记成以作业号为名的监视，约好的时刻、⏰ 与 📬 照样有：

.. code-block:: python

   test = shellwork.run("uv run pytest -q", background=True, done_within=295)   # 不等，作业交给监视 %3；上次 268 秒，加一成，过了预计还在跑就亮 ⏰

想等时在前台等它，格子头的闹钟比里面的长；被中断时作业照常跑，``test`` 还在：

.. code-block:: python

   %%loommux --done-within 250 --longest-quiet 70
   test.wait(240, longest_quiet=60);

停作业用手里的句柄：``test.cancel()``，先 SIGTERM，三秒后 SIGKILL，整组一起收。

作业在自己的进程组里，中断碰不到它。监视 ``%3`` 只跟着作业：取消它只是不跟了，作业照常跑。

协程里起的作业归这个协程收：``await job`` 只是在等它，监视被取消时作业不跟着停：

.. code-block:: python

   async def 流水线():
       job = shellwork.run(["uv", "run", "pytest", "-q"], wait=0)
       try:
           await job
       finally:
           if not job.done:
               job.cancel()

   watches.start("pipeline", 流水线());

取消监视写 ``watches["pipeline"].cancel()``，前台正忙时在看一眼里写。取消在事件循环上生效：前台这一格若同步阻塞（``time.sleep``、
一个跑很久的同步函数），事件循环被它占着，监视停在原地，取消也要等这一格结束才落地；前台的长活写成 ``await`` 的就不占。

## 环境的话

开机文件装进 kernel 的环境（体征这样的工具）对使用者说话：

.. code-block:: python

   from loommux import notify, speaker

   notify("⚠ 可用内存跌破 2G")
   say = speaker("训练进度", budget=50_000)
   say("epoch 3/10 …", wakes=False)
   say("loss 变成 NaN 了")

说的话装在他下一页末尾的 ``<notice>`` 信封里，不混进格子的输出，画过一次就不再画。他正在 ``cell`` 或 ``wait`` 里等着这台 kernel 时，话一到他就先回来，
等的事照跑，还等不等由他定。写每一句之前问一声：他正等着别的事，这一句值不值得现在就放下？晚几分钟读到结果也一样的，写 ``wakes=False``，它就等他的下一页。

一个说话者在一格里默认至多说 8,192
token，要说长话就先用 ``speaker`` 登记上界；越过上界时，它在这一格说的话换成一份报告，像 traceback 一样列出说话与登记的地方。叫醒人的与不叫的各算各的：
进度报多了，不会把 ``loss 变成 NaN 了`` 那一句也换掉。
环境的代码也可以不导入 loommux，照 workbench 的 notice 约定发一条展示消息（MIME 类型 ``application/vnd.workbench.notice``），
体征就是这样发的。约定的家在 workbench 的 ``.aktant/notifications/docs/design.md``（一行的样子与符号表也在那里）；工作区里的
工具经那里的 ``notifications.say`` 说，报上自己的名字，loommux 按名字给它记上界；不叫醒人的同样写 ``wakes=False``。

## 管别的 kernel：Kernels

kernel 的命名空间里有 ``Kernels``，连回托管这个 kernel 的守护者。用的还是那一套句柄与 ``loommux.cell``、``look``、``wait``：

.. code-block:: python

   import loommux

   build = await Kernels.create("跑测试")                   # 一句描述；工作目录省略时取这个 kernel 此刻的
   await loommux.wait(build, loommux.is_idle, done_within=30)
   woke = await loommux.cell(build, "import pytest; pytest.main(['-q'])")
   board = await Kernels.get("board")
   Kernels.id                                              # 这个 kernel 自己的号；build 的号在 build.descriptor.object_id
   await Kernels.set_description("跑全量测试")              # 任务变了，改一句这个 kernel 的描述；号不变
   await build.set_description("跑 docparts 的测试")         # 改别的 kernel 的，用它的句柄

在一格里等另一个 kernel，这个 kernel 的主壳就在这一格里忙着。要它空着，把等待登记成监视，再在外面等这个监视：

.. code-block:: python

   watches.start("build", loommux.cell(build, "import pytest; pytest.main(['-q'])", done_within=893, longest_quiet=43));   # 上次 812 秒、最长安静 38 秒，各加一成或几秒

``build`` 醒来那一页就是这个监视的输出；交这一格的调用就在等这个监视，醒来就看得到它。中断等待的那一格只是
不等了，``build`` 照常跑；要停下它，``await build.interrupt()``。

领来的 kernel 是守护者的孩子，不在这个 kernel 这一生的边界里。上面那样不说组，它就是顶层的：守护者按申请的先后发给它下一个
号，它不随这个 kernel 回收，用完 ``await build.recycle()``。要它归自己，创建时说：

.. code-block:: python

   build = await Kernels.create("跑测试", parent=Kernels.id)   # 号在这个 kernel 名下另起，例如 7/1

它进了这个 kernel 的组：这个 kernel 被回收时它随之回收，重启时不受影响。访问它写完整的号（``await Kernels.get("7/1")``，
格子头写 ``--kernel 7/1``），在命令行上也一样。``Kernels`` 要守护者
交出了地址：``loommux serve`` 总会交，IPython 里托管时见“托管守护者，领 kernel”。
