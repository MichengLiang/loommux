# 前台的一格：一个槽位，一次中断

kernel 的主壳一次执行一格。这一篇说后来的格子为什么被拒收，中断为什么只打这一格。


## 约束

下面每一条都出自实测或源码，推出的形状由它们推出。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - kernel 启动时把 SIGINT 设为忽略，只在处理消息（执行格子）期间换上中断处理（ipykernel 7.4 ``kernelapp.py``、``kernelbase.py``）；中断结束的是前台格子，事件循环上的任务存活
     - 中断只对一个已经开始执行的格子有意义；监视不受中断波及
   * - 信号只认进程与进程组。jupyter_client 的 ``interrupt_kernel`` 对 kernel 的整个进程组 ``killpg``。子进程继承"忽略"，``exec`` 以后仍是忽略；Python 的处理函数则在 ``exec`` 时复位为默认。实测整组发 SIGINT：监视在两格之间起的子进程活下来，在一格执行期间起的被打死
     - 中断只发给 kernel 进程：前台与后台只有 kernel 里面分得清；格子自己起的子进程由起它的一方收
   * - 异步格子执行时，ipykernel 用一个 Python 层的处理函数把 SIGINT 变成一次原生 asyncio 取消；Python 的信号处理函数只在主线程执行字节码时运行，而 kernel 没有登记 ``signal.set_wakeup_fd``。实测 ``await asyncio.sleep(10)`` 被中断以后 9 秒才停（https://github.com/ipython/ipykernel/issues/881）
     - kernel 在第一格执行之前登记唤醒描述符，让 SIGINT 叫醒事件循环
   * - 原生取消只送达一次；AnyIO 的 ``run_process`` 被一次原生取消以后，等子进程自然退出才返回（https://github.com/agronholm/anyio/issues/1518）
     - 前台的 ``await anyio.run_process(...)`` 中断不下来，要等子进程结束；它是这一格自己的进程，由回收兜底


## 推出的形状

### 忙时拒收

kernel 正在执行一格时，``submit`` 被守卫拒绝，原因写着正在执行哪一格。kernel 对象只有一个格子槽位；若把后来的格子
排进队列，队列里的格子没有地方显示，成了谁也看不见的状态。守卫的原因对所有人都一样：检查器、帮助信息、远程
客户端读到的是同一句话。想排队的观察者自己等到 kernel 空闲再交。

监视在跑不算忙：格子登记完监视就结束，kernel 随即空闲，这正是"格子只启动"要的样子。

``interrupt`` 的守卫要求这一格已经开始执行（读者看到了它的 ``execute_input``）。kernel 不在执行格子时忽略 SIGINT，
在这之前发出的中断会落空；守卫让这条规则在按钮上可见，而不是在监督里猜信号到了没有。


### 中断只打前台

中断要结束的是前台这一格。信号只认进程与进程组，分不出“这一格”；在 kernel 进程里面分得清：ipykernel 让同步的格子
收到 ``KeyboardInterrupt``、取消异步的格子，事件循环上的监视照常运行。所以 ``interrupt`` 只给 kernel 进程发 SIGINT，
不发给它的进程组。

jupyter_client 的做法是对整个进程组 ``killpg``，像在终端里按 Ctrl+C。可终端的 shell 把后台作业放进别的进程组，
Ctrl+C 打不到它们；kernel 的进程组里，格子起的与监视起的子进程混在一起。实测整组发会打死监视在某一格执行期间起的
子进程，两格之间起的却能活下来：kernel 平时把 SIGINT 设为忽略，子进程继承了忽略；执行格子时换上的是 Python 处理
函数，子进程 ``exec`` 以后复位为默认。kernel-wait 要守住的是“监视不受中断波及”，而且不取决于时机。

格子自己起的子进程，由起它的一方收：``subprocess.run`` 被 ``KeyboardInterrupt`` 打断时杀掉子进程，IPython 的 ``!``
也自己收（实测 0.3 秒、0.16 秒）。收不干净的有两种，涉及的都只是这一格自己起的进程，它们仍在这一生的 cgroup 里，
重启或回收时一起收掉：

* ``%%bash``：IPython 只给 bash 这一个进程发信号，bash 先走，它起的进程成了孤儿，接着运行。
* 前台的 ``await anyio.run_process(...)``：ipykernel 取消异步格子用一次原生取消，AnyIO 用掉它以后，收子进程时等它
  自然退出（https://github.com/agronholm/anyio/issues/1518），这一格随之等到子进程结束。

协程里调用同步阻塞的函数（``async def f(): time.sleep(5)``）时，中断停不住：取消要等它让出才能落下，等它让出，
这一格已经结束（https://github.com/ipython/ipykernel/issues/1239）。阻塞事件循环本来就是格子自己的选择。

异步格子的中断还要靠 kernel 里登记的唤醒。ipykernel 把中断变成一次取消，这件事由一个 Python 层的处理函数做；
Python 的信号处理函数只在主线程执行字节码时运行，而这时主线程睡在事件循环的等待里，kernel 又没有登记唤醒描述符：
信号叫不醒它，中断要等别的事情把循环叫醒（实测 ``await asyncio.sleep(10)`` 被中断以后 9 秒才停；https://github.com/ipython/ipykernel/issues/881 自
2022 年开着）。所以每个 kernel 开机时加载 ``kernel_wait.in_kernel.wakeup``：一对 socket，一端登记为唤醒描述符，另一端挂在
事件循环上读走，与 asyncio 的 ``add_signal_handler`` 用的是同一个办法。登记以后，异步格子的中断 0.2 秒以内生效；
kernel 空闲时 SIGINT 是忽略，唤醒描述符收不到东西；重启以后新进程再登记一遍。

登记发生在第一格执行之前（IPython 的 ``pre_run_cell``），不在扩展加载的那一刻：那时事件循环还没转起来，取它要经
``asyncio.get_event_loop()``，会发 ``DeprecationWarning``，Python 3.14 起直接报错（实测）。中断只对正在执行的格子有
意义，第一格开始之前登记好就够了；开机文件不经过 ``run_cell``，用不着它。
``pre_run_cell`` 也会在子壳的线程里触发（:ref:`看一眼 <看一眼：不走格子的一扇门>`），而唤醒描述符只能在主线程登记，登记的事件循环也要是主线程
的那一个：所以只在主线程上的那一次登记，子壳里的执行跳过它、不摘掉钩子。


## 边界

* 中断停不住或停不干净的三种：协程里的同步阻塞、``%%bash`` 留下的孤儿、前台的 ``anyio.run_process``（见 :ref:`中断只打前台`）。


## 考虑过、因何不取

**让后来的格子排队。**排队的格子没有地方显示，也无法单独中断或撤回。拒收并说出原因，交的人当场知道为什么交不进。

**中断照 Jupyter 对整个进程组发。**打死监视在某一格执行期间起的子进程，而且取决于时机（见 :ref:`中断只打前台`）。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 中断只打前台
     - shell 作业控制的另一半：后台作业放进别的进程组，Ctrl+C 只到前台
     - 中断只给前台；kernel 里前台由 ipykernel 分清，所以只发给 kernel 进程
   * - 登记唤醒
     - asyncio 的 ``loop.add_signal_handler``
     - ``signal.set_wakeup_fd`` 加一对 socket，信号来了叫醒事件循环
