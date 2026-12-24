# 宿主只会说 MCP 时：MCP 门

Claude Code 这类宿主只会说 MCP 时，它里面的 Agent 经守护者门上的 ``/mcp/`` 管自己的 kernel。思路与命令行一样：每样操作一个
工具，交回的醒来那一页与 IPython、命令行看到的逐字相同。不同的是会话记得默认：先 ``use`` 一台，此后交格子不用每次带号。
各个工具收什么参数，以工具表为准；除了 ``use``，都可以写 ``kernel``（它的号），不写时是默认的那一台。

## 一轮从头到尾

先声明这个会话用哪一台：

* ``use(create=true, description="给 x 跑全量测试", cwd="/home/t103o/workbench/projects/x")``：申请一台新的并设为默认，等它
  启动好再交回；第一句是守护者发给它的号与描述（``申请了 7：给 x 跑全量测试（idle）``），之后寻址写这个号。
* ``use(kernel="7")``：把一台已有的（比如上下文压缩以前用的那台）设为默认。
* ``use()``：问一句此刻的默认是哪台，交回它的号、描述与开场白。默认记在服务器那一侧，Agent 的上下文压缩以后它还在。

任务变了，改一句描述：``use(kernel="7", description="改查日志")``。接手别人交来的一台、开始做新的事时也这样写，设为默认的同时
说出它此后在做什么；看板、页面与开场白上读到的就是这一句。号不变，握着号的地方都不受影响。在格子里改，写
``await Kernels.set_description("改查日志")``。只写描述、不写号，``use`` 不替你猜是要申请还是要改哪一台，会说出两种写法。

然后交、看、等。等多久、要不要全文是参数，``source`` 里只有源码：

.. code-block:: text

   cell(done_within=48, longest_quiet=33, source='import subprocess; subprocess.run(["uv", "run", "pytest", "-q"])')
   look(source='Out[3].splitlines()[-40:]')
   wait(done_within=20, longest_quiet=33)

两个数照上一次估：这套测试上次跑了 43 秒，两行输出之间最长隔了 28 秒，各加几秒或一成；过了预计还在跑，就照进度估还要多久，
``wait`` 写剩下的。写在源码第一行的格子头里（``%%loommux --done-within 48 --longest-quiet 33``）也认，意思一样。两处都写时以参数为准，参数没写的
那几样仍听格子头；只有 ``kernel`` 两处要指同一台，指着两台会被拒。

闹钟先响时那一格照常在跑，第一行写着 ``还在跑 · 等满 10 s · 接着等用 wait``（静默先响时是 ``10 s 没有新输出``；写了预估的是 ``过了预计的 31 s``、``安静过了预计的 8 s``）。等着的时候来了信或要紧的话，
同样先回来，写着 ``有话到了``，话在末尾的 ``<notice>`` 里：先办那句话，再定接着 ``wait``，还是停掉它。查状态、读旧输出、在输出里找一个词，都是 ``look``
一段 Python；kernel 里的 ``Kernels`` 能问守护者别的事。

## 测试在跑，手上还有活

测试要跑一阵，这边还有一份 diff 没读。放下它，先做手上的，读完再定下一步。

.. code-block:: text

   cell(source='tests = shellwork.run("just t", cwd=project, background=True, done_within=20)')

   Out[8] · 32 ms:
   %6 在后台，约在 20s 以后

.. code-block:: text

   cell(source='print(shellwork.run("git diff", cwd=project, capture_output=True, text=True).stdout)')

读到了 diff，才知道接下来有没有事：要改一处，就去改；测试已经白跑了，就 ``tests.cancel()``，改完再起。都做完了，它还没好，要的东西
只有时间到了才有，这时才等，单独交：

.. code-block:: text

   wait(done_within=15, longest_quiet=15)

把 ``git diff`` 与 ``wait`` 写进同一条消息，两页要等测试跑完才一起到手，那段时间就白等了。

也可能手上一直有事，它先跑完了。那就不用等：结局在你下一页的末尾。

.. code-block:: text

   <notice>
   📬 watch %6 · 13.4 s:
   %6 · 退出码 0 · 耗时 13s · 最长安静 1s
   </notice>

## 看图

一格 ``display`` 出来的图（``plt.plot`` 画的图、PIL 图、``IPython.display.Image``）作为图片块交回，与前后的字按先后排着：
``display`` 几张，就看到几张。怎样看由你在 kernel 里定好再 ``display``：要一块细看就先裁，要省一点就先缩，例如工作区的
``look_ipython``：

.. code-block:: text

   cell:  %run /home/t103o/workbench/.aktant/look_ipython/api.py
          look("plot.png", (0.5, 0.0, 1.0, 0.5), budget="read")

输出超了上界时整格换成提示语，图也在被换掉的那一格里，提示语说有几张图。不想重跑那一格，就在 ``look`` 里把它取回来：
``Out.raw(12)`` 是那一格原样的一串（字是 ``str``，图会显示自己），把要看的那一张作为最后一个表达式，它作为图片块再交回一次：

.. code-block:: text

   look:  [i for i, p in enumerate(Out.raw(12)) if not isinstance(p, str)]
   look:  Out.raw(12)[3]

SVG 是一段代码，不是位图：它只以 ``text/plain`` 交回。想把它当图看，在 kernel 里转成位图再 ``display``。

## 子 kernel 与别人的 kernel

往子 kernel 交一格，``kernel`` 写完整的号，它只管这一格，不改默认：

.. code-block:: text

   cell(kernel="7/1", done_within=600, source="...")

用 ``use(create=true, description="跑测试", parent="7")`` 申请一个孩子时，默认随之换到孩子；只想开一台而不换默认，在默认的那一台里
写 ``await Kernels.create("跑测试", parent=Kernels.id)``。看一眼别人的 kernel 也写 ``kernel``：不设默认，就不算在用它。
默认换走时按住也跟着换走（下面“在场”）：主 kernel 正跑着长任务、又想开一个孩子时，用 ``Kernels.create`` 开，默认与按住都留在
主 kernel 上。守护进程把自己的地址交给了每个 kernel，kernel 里的 ``Kernels`` 照常能用。

## 在场

会话连着（宿主开着它的 ``GET`` 流）时，MCP 门替会话按住默认的那一台：管理员的看板上这一家算“有人在”，按离开多久回收时不会
收它。宿主退出，流断开，按住随之松开。换默认就换按住。管理员要收它，照常回收；之后再交格子，工具交回“默认的那一台已经不在
了，先 use”。
