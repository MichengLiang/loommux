# 前台的一格：一个槽位，一次中断

kernel 的主壳一次执行一格。这一篇说交来的格子为什么原样执行，后来的格子为什么被拒收，中断为什么只打这一格，每一格为什么
一定有回执。


## 约束

下面每一条都出自实测或源码，推出的形状由它们推出。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - IPython 在认出 cell magic 之前，对整格执行清理转换（``cleanup_transforms``）。IPython 9 的 ``classic_prompt`` 是为人往终端里粘贴 doctest 写的（https://github.com/ipython/ipython/pull/15110）：只要有一行匹配 ``^\s*>>>``，缩进的也算，就剥掉整格每一行的 ``>>>``、``...`` 前缀并 dedent；赋值的三引号字符串不受保护。实测 ``%%apply_patch`` 正文里的上下文行、``x = """…"""`` 里的 doctest 都被删掉，不报错（loommux#024）
     - kernel 里不剥提示符：交来的是源码，不是粘贴的会话记录
   * - kernel 启动时把 SIGINT 设为忽略，只在处理消息（执行格子）期间换上中断处理（ipykernel 7.4 ``kernelapp.py``、``kernelbase.py``）；中断结束的是前台格子，事件循环上的任务存活
     - 中断只对一个已经开始执行的格子有意义；监视不受中断波及
   * - 信号只认进程与进程组。jupyter_client 的 ``interrupt_kernel`` 对 kernel 的整个进程组 ``killpg``。子进程继承"忽略"，``exec`` 以后仍是忽略；Python 的处理函数则在 ``exec`` 时复位为默认。实测整组发 SIGINT：监视在两格之间起的子进程活下来，在一格执行期间起的被打死
     - 中断只发给 kernel 进程：前台与后台只有 kernel 里面分得清；格子自己起的子进程由起它的一方收
   * - 异步格子执行时，ipykernel 用一个 Python 层的处理函数把 SIGINT 变成一次原生 asyncio 取消；Python 的信号处理函数只在主线程执行字节码时运行，而 kernel 没有登记 ``signal.set_wakeup_fd``。实测 ``await asyncio.sleep(10)`` 被中断以后 9 秒才停（https://github.com/ipython/ipykernel/issues/881）
     - kernel 在第一格执行之前登记唤醒描述符，让 SIGINT 叫醒事件循环
   * - IPython 9.19.1 的 ``run_cell_async`` 在编译与执行正文之前，依次触发 ``pre_execute`` 与 ``pre_run_cell`` 的回调；这时 ipykernel 已经换上中断处理、发出了 ``execute_input``。``EventManager.trigger`` 对每个回调 ``except (Exception, KeyboardInterrupt)``：打印回溯，接着调下一个，再接着执行正文（``IPython/core/events.py``；接住中断是为了收尾钩子里的中断不打垮 kernel，https://github.com/ipython/ipython/issues/11630）。实测交完立刻中断，六次里六次落在 workbench 开机文件装的体征的 ``pre_run_cell`` 里，格子照常跑完（loommux#025；开头钩子上的这个副作用报在 https://github.com/ipython/ipython/issues/15502）
     - 落在开头回调里的中断也要结束这一格：kernel 里接住它，在正文执行之前兑现
   * - ``transform_ast`` 里的变换抛出 ``InputRejected`` 以外的异常，IPython 警告并把它摘掉；``InputRejected`` 以“执行之前出错”收场，错误名是 ``InputRejected``（``IPython/core/interactiveshell.py`` 的 ``transform_ast``）
     - 兑现不靠在变换里抛出：把正文换成一句 ``raise KeyboardInterrupt``
   * - 回调之后、正文之前（存历史、编译、AST 变换）冲出 ``run_cell_async`` 的 ``KeyboardInterrupt``，由 ``_run_cell`` 的 ``except BaseException`` 接住，这一格以错误结束，``execute_reply`` 照常（2026-12-09 实测：在这三处各拖慢 0.8 秒再中断）
     - 那一段不用另管
   * - 异步格子执行时，ipykernel 换上的处理函数只排一次取消，回调里不会出现 ``KeyboardInterrupt``；取消在格子第一次让出时落下（实测 0.05 秒以 ``CancelledError`` 结束）
     - 异步格子照现有的取消，不另管
   * - ipykernel 7.4 的 ``dispatch_shell`` 对处理函数冲出的 ``Exception`` 与 ``KeyboardInterrupt`` 都只记一行日志，照发 idle，不补回执（``kernelbase.py``）。``execute_input`` 在 ``do_execute`` 之前发出，守卫已经放行；正文之前（``do_execute`` 里替 IPython 做的输入转换）与正文之后（组装、发出回执）各有一段不在 IPython 手里，中断落在那里，读者等不到回执，这一格永远在跑、后来的格子被拒收（实测两段都卡死，``finish_metadata`` 抛出异常时也一样；loommux#026。上游 https://github.com/ipython/ipykernel/issues/845 自 2022 年开着）
     - 每个请求都要有回执；回执发没发，只有发它的 kernel 知道，补在 kernel 里
   * - 回执与 idle 走两个通道，先后不定（:ref:`读者把 Jupyter 消息译成事件` 的约束）
     - 守护者那边只看得到“还没到”，分不出“不会来”：不在那边计时
   * - 格子号由 IPython 在 ``run_cell_async`` 里推进，推进以后才存历史；中断落在那之前的一格占不到号，下一格拿到同一个号，两格的输出在历史里混在一起（实测）
     - 补回执时把号占上，原文存进历史
   * - 补回执的那一段再来一个中断，同样冲出处理函数（实测重新卡死）
     - 补的那一段不再接收中断
   * - 原生取消只送达一次；AnyIO 的 ``run_process`` 被一次原生取消以后，等子进程自然退出才返回（https://github.com/agronholm/anyio/issues/1518）
     - 前台的 ``await anyio.run_process(...)`` 中断不下来，要等子进程结束；它是这一格自己的进程，由回收兜底


## 推出的形状

### 交来的就是要跑的：不剥提示符

交一格的人（Agent、程序、页面上的人）交的是源码。IPython 的提示符剥离是为另一种输入设的：人从终端或文档里复制一段
带 ``>>>`` 的会话，粘进来就能跑。它在认出 cell magic 之前对整格动手，分不出哪一行是会话记录，哪一行是 ``%%apply_patch``
的上下文或字符串里的一段 doctest，所以改写是悄悄的：补丁对不上，写进文件的 docstring 少了提示符，哪里都不报错。

所以每个 kernel 开机时加载 ``loommux.in_kernel.verbatim``，把 ``classic_prompt`` 与 ``ipython_prompt`` 从 IPython 的清理
转换里摘掉；别的转换照旧：去掉开头的空行与公共缩进，化掉格子头（:ref:`格子头：提交与等待写在一起`）。代价落在粘贴会话
记录的一方：带 ``>>>`` 的一段得到 ``SyntaxError``，当场看得见，去掉提示符再交。


### 忙时拒收

前台那一格没跑完时，``submit`` 被守卫拒绝，原因写着是哪一格、接着怎样做（:ref:`主壳还被占着：两处都说下一步`）。kernel 对象只有一个格子槽位；若把后来的格子
排进队列，队列里的格子没有地方显示，成了谁也看不见的状态。守卫的原因对所有人都一样：检查器、帮助信息、远程
客户端读到的是同一句话。想排队的观察者自己等到 kernel 空闲再交。

监视在跑不算忙：格子登记完监视就结束，kernel 随即空闲，这正是"格子只启动"要的样子。

``interrupt`` 的守卫要求这一格已经开始执行（读者看到了它的 ``execute_input``）。kernel 不在执行格子时忽略 SIGINT，
在这之前发出的中断会落空；守卫让这条规则在按钮上可见，而不是在监督里猜信号到了没有。
守卫放行以后，中断还可能落在 IPython 执行正文之前的回调里，见 :ref:`落在开头钩子里的中断`。


### 中断只打前台

中断要结束的是前台这一格。信号只认进程与进程组，分不出“这一格”；在 kernel 进程里面分得清：ipykernel 让同步的格子
收到 ``KeyboardInterrupt``、取消异步的格子，事件循环上的监视照常运行。所以 ``interrupt`` 只给 kernel 进程发 SIGINT，
不发给它的进程组。

jupyter_client 的做法是对整个进程组 ``killpg``，像在终端里按 Ctrl+C。可终端的 shell 把后台作业放进别的进程组，
Ctrl+C 打不到它们；kernel 的进程组里，格子起的与监视起的子进程混在一起。实测整组发会打死监视在某一格执行期间起的
子进程，两格之间起的却能活下来：kernel 平时把 SIGINT 设为忽略，子进程继承了忽略；执行格子时换上的是 Python 处理
函数，子进程 ``exec`` 以后复位为默认。loommux 要守住的是“监视不受中断波及”，而且不取决于时机。

格子自己起的子进程，由起它的一方收：``subprocess.run`` 被 ``KeyboardInterrupt`` 打断时杀掉子进程，IPython 的 ``!``
也自己收（实测 0.3 秒、0.16 秒）。收不干净的有两种，涉及的都只是这一格自己起的进程，它们仍在这一生的 cgroup 里，
重启或回收时一起收掉：

* ``%%bash``：IPython 只给 bash 这一个进程发信号，bash 先走，它起的进程成了孤儿，接着运行。
* 前台的 ``await anyio.run_process(...)``：ipykernel 取消异步格子用一次原生取消，AnyIO 用掉它以后，收子进程时等它
  自然退出（https://github.com/agronholm/anyio/issues/1518），这一格随之等到子进程结束。

后台的那一半是 shellwork 的作业（:ref:`外部命令是 shellwork 的作业`）：每个作业在自己的会话里，信号本来就到不了它；前台在等
它时，中断结束的只是这次等待，作业照常跑，停它是 ``job.cancel()``。这一点也写进中断的说明：读的人从 Jupyter 与终端带来的
是“整组都停”，按下之前要知道哪些停、哪些不停、不停的去哪里停。

作业卡在 ``run()`` 的等待里时，要停的往往是作业，不是这一格：在看一眼里 ``shellwork.jobs[-1].cancel()``，作业整组收掉，``run()`` 看到它
结束就返回，赋值照常完成（2026-12-12 实测）。按中断则只结束等待：赋值没有完成，作业转为待处理。所以说明先教看一眼里取消，
中断留给“只想不等了”。这条路是读者实测里读的人自己想到、问出来的（2026-12-12）。

协程里调用同步阻塞的函数（``async def f(): time.sleep(5)``）时，中断停不住：取消要等它让出才能落下，等它让出，
这一格已经结束（https://github.com/ipython/ipykernel/issues/1239）。阻塞事件循环本来就是格子自己的选择。

异步格子的中断还要靠 kernel 里登记的唤醒。ipykernel 把中断变成一次取消，这件事由一个 Python 层的处理函数做；
Python 的信号处理函数只在主线程执行字节码时运行，而这时主线程睡在事件循环的等待里，kernel 又没有登记唤醒描述符：
信号叫不醒它，中断要等别的事情把循环叫醒（实测 ``await asyncio.sleep(10)`` 被中断以后 9 秒才停；https://github.com/ipython/ipykernel/issues/881 自
2022 年开着）。所以每个 kernel 开机时加载 ``loommux.in_kernel.wakeup``：一对 socket，一端登记为唤醒描述符，另一端挂在
事件循环上读走，与 asyncio 的 ``add_signal_handler`` 用的是同一个办法。登记以后，异步格子的中断 0.2 秒以内生效；
kernel 空闲时 SIGINT 是忽略，唤醒描述符收不到东西；重启以后新进程再登记一遍。

登记发生在第一格执行之前（IPython 的 ``pre_run_cell``），不在扩展加载的那一刻：那时事件循环还没转起来，取它要经
``asyncio.get_event_loop()``，会发 ``DeprecationWarning``，Python 3.14 起直接报错（实测）。中断只对正在执行的格子有
意义，第一格开始之前登记好就够了；开机文件不经过 ``run_cell``，用不着它。
``pre_run_cell`` 也会在子壳的线程里触发（:ref:`看一眼 <看一眼：不走格子的一扇门>`），而唤醒描述符只能在主线程登记，登记的事件循环也要是主线程
的那一个：所以只在主线程上的那一次登记，子壳里的执行跳过它、不摘掉钩子。


### 落在开头钩子里的中断

守卫放行的那一刻，这一格已经开始执行，正文却还没有：IPython 先依次调 ``pre_execute`` 与 ``pre_run_cell`` 的回调（环境装的
钩子，例如 workbench 开机文件装的体征，每一格之前扫一遍 ``/proc``），再存历史、编译、执行。中断落在回调里时，IPython 把它
当成回调出了错：打一段回溯，接着跑正文。交了一格马上中断的人（程序、看门狗、伙伴）以为停了，格子却跑完。

所以每个 kernel 开机时加载 ``loommux.in_kernel.interrupt``。它在主线程上接管这两个事件的触发：回调照常一个个调，被中断
打断的那一个就停在那里，不打印，记下“来过一次中断”，接着调下一个，开头与收尾的钩子照旧成对。IPython 执行正文之前的
AST 变换看到这一笔，就把这一格的正文换成一句 ``raise KeyboardInterrupt("中断落在正文执行之前，这一格的代码一行也没有执行")``。
这一格于是像中断落在第一行那样结束：一条 ``KeyboardInterrupt`` 的回溯，``execute_reply`` 照常，原文照常进历史，格子号照常
推进。回调本身照旧能被打断，一个慢的或卡住的钩子拖不住中断。

那一笔在每一格的 ``pre_execute`` 开头清掉：语法错误的格子走不到 AST 变换，留下的一笔不会落到下一格头上。别的事件、别的
线程（看一眼在子壳里也触发这些事件）原样交给已经包在 ``events.trigger`` 上的前一层（:mod:`loommux.in_kernel.figures`
在那里按线程分 ``post_execute``），链不断开。

它与 ``loommux.in_kernel.wakeup`` 各是一条等上游修好就删的绕路，各等各的：唤醒等 https://github.com/ipython/ipykernel/issues/881，
这里等 https://github.com/ipython/ipython/issues/15502（IPython 接住回调里的中断，原是为收尾钩子，开头钩子上的副作用报在那里）。
寿命不同，所以不并在一起。


### 回执一定发出

Jupyter 的协议里，每个执行请求都有一份回执；读者等到回执与 idle 两条收尾消息，才认这一格结束
（:ref:`读者把 Jupyter 消息译成事件`）。ipykernel 有两段不在 IPython 手里：正文之前，它先替 IPython 做一次输入转换；正文
之后，它组装并发出回执。中断或一个意外的异常冲出这两段时，``dispatch_shell`` 记一行日志、照发 idle，回执不发。读者等不到
它，这一格永远在跑，后来的格子被拒收，只能重启。正文之后那一段，恰是格子快结束、看门狗或人按下中断的时刻。

回执发没发，只有发它的那一方知道。所以每个 kernel 开机时加载 ``loommux.in_kernel.reply``：它包住 ipykernel 的执行请求
处理函数，记着这次请求的回执发出没有。处理函数冲出 ``KeyboardInterrupt`` 或异常、回执还没发时，由它补上：先在主线程把
SIGINT 设为忽略，补的这一段不再被打断（处理函数返回以后，ipykernel 照常换回）；在 iopub 上发出这个错误，再发一份 ``status``
为 ``error`` 的回执；idle 由 ipykernel 照常发。这一格于是以错误结束，读者、这一生的历史与页面看到的是同一份。回执已经
发出以后才冲出来的，不再补：一个请求只有一份回执。

错误怎样说：

* 中断落在正文之前：``KeyboardInterrupt``，话与 :ref:`落在开头钩子里的中断` 的那一句相同，在一处定义。这时 IPython 还没
  推进格子号，补的同时把号占上、原文存进历史：这一格就是 ``In[n]``，下一格是 ``In[n+1]``。
* 中断落在正文之后：``KeyboardInterrupt``，“中断落在正文执行之后、回执发出之前：正文已经执行到头，成败看上面的输出”。
  结局仍是 ``error``：交了中断的一方（看门狗、程序）看到 ``error``，才认得出中断落了地。
* 别的异常：它自己的名字、话与回溯。

看一眼走子壳的线程，收不到中断；冲出来的只会是异常，补的回执走它自己的通道。补了一份回执，就在日志里记一条
（:ref:`日志：发生过什么，写给看守的人与复盘的人`）：笼统地接住异常，要么交回，要么写下。


## 边界

* 中断停不住或停不干净的三种：协程里的同步阻塞、``%%bash`` 留下的孤儿、前台的 ``anyio.run_process``（见 :ref:`中断只打前台`）。
* 异步格子的中断照旧是一次取消，落在开头回调期间也一样：正文开头那段同步的代码执行到第一次让出才停。
* 进入包住处理函数的那一层之前、补回执时把中断设为忽略之前，各剩几微秒：中断落在那里，这一格仍等不到回执（推断，没有
  撞上过）。


## 考虑过、因何不取

**留着提示符剥离，方便粘贴。**方便归粘贴的人，代价归看不见改写的人：他交的补丁、写的文件被改了，却没有一处告诉他。
不剥时，粘贴的人碰到的是一个当场看得见的错误。

**等上游修。**https://github.com/ipython/ipython/pull/15386 改用分词器保护字符串里的提示符，保护不到 cell magic 的正文：
那里本来就不是 Python。

**让后来的格子排队。**排队的格子没有地方显示，也无法单独中断或撤回。拒收并说出原因，交的人当场知道为什么交不进。

**中断照 Jupyter 对整个进程组发。**打死监视在某一格执行期间起的子进程，而且取决于时机（见 :ref:`中断只打前台`）。

**开头回调期间把中断换成只记一笔，钩子跑完整再兑现。**钩子不会被拦腰截断，可一个慢的或卡住的钩子就把中断拖住了：
实测钩子睡 6 秒时，中断 6.04 秒才生效（PEP 475：信号处理函数返回以后 ``sleep`` 续满），接住回调里的中断只要 0.27 秒。
钩子被打断本来就是 IPython 一直以来的样子，钩子的作者照它写；还会把异步格子的处理函数换掉再换回。

**在 ``trigger`` 里把中断重新抛出去。**后面的回调不再调，存历史在回调之后，这一格不进历史，开头与收尾的钩子也不成对。

**AST 变换里抛 ``InputRejected``。**这一格以“输入被拒”结束，错误名不是 ``KeyboardInterrupt``，读的人认不出它被中断了。

**守护者那边等一等再发信号。**守护者看不到回调什么时候跑完；kernel 里面分得清，与“中断只打前台”同一个缘故。

**守护者在 idle 以后有界地等回执（loommux 0.4 等 2 秒）。**回执晚于 idle 到达是常态，守护者只看得到“还没到”，等多久都是猜：
负载高时晚到的回执被提前收尾；kernel 里的记录器也靠这两条消息收尾，还要另一份同样的猜。

**在 kernel 里一段一段地堵（包住 ``transform_cell``、``finish_metadata``……）。**段数随 ipykernel 的实现变，堵不完；包住处理
函数一处，两段都在里面。

**只管 ``KeyboardInterrupt``。**冲出处理函数的异常同样让这一格永远在跑（实测 ``finish_metadata`` 抛出），根因都是“处理函数
结束了，回执没发”。

**不占号，让记录器遇到同号的新一格时丢掉旧行。**被中断的那一格从历史里消失，页面上两格仍指着同一个 ``In [n]``。

**结局记 ``aborted``。**页面说“没有执行”；正文之后那一段，代码其实跑完了。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 不剥提示符
     - loommux 0.4 的 ``kernel/launch.py``（归档在 workbench 的 ``projects/loommux-archive/``）
     - Agent 交的是源码，不是粘贴的会话记录；IPython 的提示符剥离在认出 cell magic 之前执行
   * - 中断只打前台
     - shell 作业控制的另一半：后台作业放进别的进程组，Ctrl+C 只到前台
     - 中断只给前台；kernel 里前台由 ipykernel 分清，所以只发给 kernel 进程；后台的作业在 shellwork 里各有进程组与句柄
   * - 登记唤醒
     - asyncio 的 ``loop.add_signal_handler``
     - ``signal.set_wakeup_fd`` 加一对 socket，信号来了叫醒事件循环
   * - 回执一定发出
     - ipykernel 的 ``_send_abort_reply``：没有执行的请求，也补一份合成的回执
     - 一个请求一份回执，由 kernel 补
