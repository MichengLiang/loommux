# 交一格并等它

``cell`` 交一格，再等这一格结束。两个闹钟默认各 10 秒，所以直接调用最多 10 秒就带着原因回来；格子在 kernel 里照常跑，想接着
等就再等。

.. code-block:: python

   woke = await loommux.cell(build, "import report; report.build()")
   woke                                         # 醒来那一页

下面格子头的每个说法，在程序里都有对应的参数：
``cell(build, source, full_output=True, watches=("test",), done_within=893, longest_quiet=43)``（测试上次 812 秒、最长安静 38 秒，各加几秒或一成，取大的）。

## 读醒来那一页

一格一段。第一行是它的全部元信息：``Out[3] · 1.2 s`` 是跑完了，耗时取自 kernel，下一次闹钟照它定；出错时回溯就在下面的
输出里，输出太长被换成提示语时，错误才写在这一行（``Out[3] · 0.8 s · ZeroDivisionError: division by zero``）；闹钟先响时接着
``还在跑``，再说是哪个闹钟先响：到点写 ``过了预计的 31 s``（没写预估时是 ``等满 10 s``），它可能还在慢慢往前走；静默写
``安静过了预计的 8 s``（没写时是 ``10 s 没有新输出``；只写了 ``done_within`` 时后面还有一项 ``longest_quiet 没写``），
多半是卡住了。秒数是这一次的闹钟，下一次调的就是它。写着 ``有话到了`` 的，是等着的时候来了信或要紧的话，它照跑，话在末尾的 ``<notice>`` 里。末尾写着下一步 ``接着等用 wait``。没有执行、丢了、
kernel 被回收，也写在这一行。
后面有输出时这一行以冒号结束，下面就是输出，原样：

* 还在跑：最后 5 行，那是进度。
* 结束了：看得见的字在 8,192 个 token 以内就整段给；超了，这一次换成一段提示语，说清有多少、原文在哪、怎样一次读完。原文
  整段留在 kernel 对象与这一生的历史里，一个字不少。它交出去的作业还在跑时，提示语之后照样附上最后 5 行。

点名的监视各一段，第一行是 ``watch <名字> · <耗时>``，同样的规矩。最后，环境有话说时（例如体征说内存紧）、别人寄信来时，装在
``<notice>`` 与 ``</notice>`` 之间，不随输出省略，画过一次就不再画。

## 格子头：在格子里说怎样交付、怎样等

.. code-block:: text

   %%loommux --full-output --done-within 900 --longest-quiet 120 --watch test

* ``--full-output``：醒来那一页整段交付这一格的输出，不受上界。它是这一格的约定，交的时候说；等多久都不改变它交出什么。
* ``--done-within``、``--longest-quiet``：两个闹钟的秒数。
* ``--watch NAME``：只等这一格登记的这几个监视，可以写几个，任何一个结束就醒；不写时等它登记的全部。

格子头写在第一行。它在 kernel 里化成一个空行，正文就是这一格本身，顶层 ``await`` 照常；原文连同格子头进历史。

## 长任务登记成监视，再等它

要跑很久的事登记成监视，这一格马上结束，kernel 随即空闲；交它的这一次调用照样等它：

.. code-block:: python

   woke = await loommux.cell(build, '%%loommux --done-within 900 --longest-quiet 120\nwatches.start("test", run_tests());')

这一次调用等到 ``test`` 结束才回来，那一页画出这个监视与它的输出。不写 ``--watch``，等的是这一格登记的全部，任何一个结束就醒；
登记了几个、只想等其中几个，在格子头点名。这一格出错，或者点名的那个它没有登记，立刻醒。只认这一格登记的：同名的旧监视
早已结束，不会让人一提交就醒。此刻不想等，登记时约个时间（``watches.start("test", run_tests(), background=True, done_within=893)``，上次 812 秒加一成）：这一格不等它，
到点还在跑，每一页末尾的信封里亮 ``⏰``，直到你等它、再约（``background``）或取消它。

## 自己定唤醒条件

.. code-block:: python

   woke = await loommux.wait(
       build, loommux.watch_finished("test"), done_within=3600, longest_quiet=600, on=loommux.watch_part("test"),
   )

格子头只说得出名字；唤醒条件要写成 Python、或者等的不是这一格登记的东西（别的格子登记的监视、kernel 空闲）时，用 ``wait``，
并用 ``on`` 交出等的那一部分，否则别的监视、环境说话都会重拨静默闹钟。等到一半走开就行，被等的东西照常运行。

## 忙时拒收与中断

前台那一格没跑完时，再交一格被拒（``CommandUnavailableError``，原因写明是哪一格）：用 ``wait`` 等它跑完再交，或者看一眼。
``await build.interrupt()`` 只打前台这一格：信号只发给 kernel 进程，监视、格子与监视起的子进程都收不到它。子进程停不停看起它的
一方：``subprocess.run`` 自己 kill 掉子进程，``Popen`` 起的照常跑；shellwork 的作业在自己的进程组里，停它是 ``job.cancel()``。
