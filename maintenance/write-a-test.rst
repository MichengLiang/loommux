# 写一条测试

五步，几分钟读完。为什么这样定，在 :ref:`loommux 的测试：分几层、怎样判、什么时候跑什么`，想推翻或改规矩时再读。

## 一句话说出它守的约定

什么情形下，外面的人应当看到什么。这句话就是函数名：``test_a_dead_kernel_takes_no_cells_until_it_is_restarted``。说不出来时，缺的是约定，先去
:ref:`loommux 规格` 找那一节，或把它想清楚。

## 放进坏了该去改的那一家

问一句：**这条约定坏了，该去改谁？** 答案是 ``src/loommux/`` 下的哪个包，就放 ``tests/`` 下同名的目录，哪怕要起真的 kernel 才看得见：中断是
``in_kernel`` 答应的，就住 ``tests/in_kernel/``。每一家的 ``conftest.py`` 开头写着它答应什么、手边有什么，一眼看全：

.. code-block:: sh

   head -n 12 tests/*/conftest.py

文件跟着源码的模块起名，先找那一份，接着往里加；没有才新开一个，开头一句说这个文件验什么，指到规格或设计的那一节。

## 选写法，用手边的夹具

照约定落在哪里选，能用前面的就不用后面的：前面的快，红了也指得更准。参数都写类型。

**一个函数，几种情形各有结果。** 写成参数化的例子，边界的前一刻、那一刻、后一刻都写出来：

.. literalinclude:: ../tests/observer/test_page.py
   :language: python
   :pyobject: test_milliseconds_are_written_until_they_round_to_a_whole_second

**kernel 对象收到什么、变成什么样。** 用 ``puppets``，一台没有进程的：命令照常从句柄按，就绪、输出、退出由测试说出。

.. literalinclude:: ../tests/keeper/test_lives.py
   :language: python
   :pyobject: test_a_dead_kernel_takes_no_cells_until_it_is_restarted

**格子真的跑起来才看得见。** 夹具 ``idle_kernel`` 交来一台空闲的真 kernel，``ran`` 交一格，要它跑完、没有出错。要自己看那一页、验闹钟或出错时，用
``loommux.cell``。

.. literalinclude:: ../tests/in_kernel/test_outputs.py
   :language: python
   :pyobject: test_out_belongs_to_the_kernel_not_to_the_namespace_listing

**等它变成某个样子。** 重启、退出、看板更新都要一会儿，用 ``becomes`` 等状态，不睡：

.. literalinclude:: ../tests/in_kernel/test_life_history.py
   :language: python
   :pyobject: test_a_cell_carries_the_number_ipython_gave_it_and_a_new_life_counts_from_one

**趁它还在跑的时候去看。** 让格子停在一扇门前，看完再放它走。睡几秒来凑，机器一忙就不准了：

.. literalinclude:: ../tests/in_kernel/test_outputs.py
   :language: python
   :pyobject: test_a_look_reads_the_tail_of_a_cell_still_running

要开 HTTP 或 MCP 的门，用 ``daemon(door=True)``、``daemon(mcp=True)``。还缺什么，先看 :ref:`共用的夹具` 那张表，多半已经有了；自己写的辅助留在这个文件
里，第二个文件也要用时再搬。

标记不用想：用了这些夹具就自动算集成测试。只有在测试里自己起进程、开端口时，才写 ``@pytest.mark.integration``。

**要按进程号或进程组发信号、收进程。** 在文件开头写 ``pytestmark = pytest.mark.own_world``：正文在自己的进程世界里跑，失守了也打不到别人。为什么、哪些放不进去，
见 :ref:`会收进程的代码怎样测`。

## 先估它要多久，再跑

它做了哪几件事，加起来就是该用的时间。先说出这个数，再跑，对照末尾列出的最慢五条：

.. code-block:: sh

   just t tests/keeper/test_lives.py                # 一个文件
   just t tests/keeper/test_lives.py::test_a_dead_kernel_takes_no_cells_until_it_is_restarted

.. list-table:: 2026-12-14 闲时一条一条跑，量到的
   :header-rows: 1
   :widths: 66 34

   * - 一条测试做的事
     - 大约
   * - 只调函数，或推着走一台 ``puppets``
     - 几毫秒
   * - 起一台真 kernel，交几格，连同开门
     - 0.7 秒
   * - 再重启一次
     - 多 0.6 秒
   * - 起一次 ``loommux serve``
     - 1.4 秒

差了好几倍，就有一件你不知道的事，去问它在等什么。恰好十秒多，多半是白等了一次默认的闹钟：登记了有意不结束的监视，却没有写 ``background=True``。

确实要更久的（单元测试超过一秒，别的超过八秒），在测试上面写 ``@pytest.mark.fail_slow("40s")``，留到估的三五倍，旁边一句写估的根据。

## 看它失败一次

把它守的那一行源码改坏，再跑，看它变红，红的理由正是这条约定；再改回来。没有红过的测试，还不知道它认不认得出错。改的是 ``contract``、
``keeper/selection.py``、``keeper/sleeps.py``、``observer/conditions.py`` 或 ``observer/page.py`` 时，``just mutate keeper.selection`` 这样的一句替你逐处改坏，列出没有人认得出的。

守的是 ``src/loommux/in_kernel/`` 时，在副本里改坏：日常的守护者新开一台 kernel，读的就是这棵树，改坏的那几秒里，别人的 kernel 会带着它出生。

.. code-block:: sh

   mkdir -p tmp/broken
   git ls-files -co --exclude-standard src tests pyproject.toml | tar c -T - | tar x -C tmp/broken
   cd tmp/broken                                    # 改坏这里的 src/，再跑；看完删掉 tmp/broken
   PYTHONPATH=$PWD/src ../../../../.venv/bin/python -m pytest tests/in_kernel/test_watches.py

提交之前跑完你动过的那几家（``just t tests/keeper``）；交付前再跑 ``just check``，整个验收一遍。

## 红了怎么办

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - 看见什么
     - 怎么办
   * - 断言不合
     - 它住在哪一家，就先去看 ``src/loommux/`` 下的哪个包。约定真的变了，才改测试，连同规格与设计
   * - “没有住处。先答一句：它说的约定坏了，该去改谁？”，或“住在 contract/，单元测试只用得到 contract 与它下面的包”
     - 放错了地方，下面几行写着搬去哪
   * - “是第二份，……已经有一模一样的”
     - 删掉自己抄来的，用它指出的那一份
   * - 说该标哪一层
     - 测试里自己起了进程或开了端口，照它说的标
   * - 断言都过，却因为太慢而红
     - 单独再跑一次。回到估的上下，是刚才机器忙；还差得远，去问它在等什么，不为消红放宽预算
   * - 时红时绿
     - 当成产品的缺陷去查，``just stress`` 让它常常出现。不加重试，不调大时限；怎样判见 :ref:`判据只取决于被测的树`
