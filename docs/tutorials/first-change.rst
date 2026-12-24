# 第一次改动：从一行字走到提交之前

在这个项目里改一处小东西，把平时每次都要走的几步走一遍，最后撤销。跑命令的时间加起来一分钟上下。不用先读设计与规格：要改哪个话题，到那时才读它那一篇。

## 开始之前

.. code-block:: console

   $ cd /home/t103o/workbench/projects/loommux
   $ git status --short
   $ just

这棵工作树几个人共用。下面要动四个文件：``src/loommux/observer/page.py``、``src/loommux/observer/waiting.py``、``src/loommux/help.json``、``tests/observer/test_page.py``。
``git status`` 里列着其中哪一个，就是有人正改着它，换个时候再来；列着别的不碍事。

``just`` 列出全部命令，各写着什么时候用。这一篇只用到 ``just t`` 与 ``just generated``。

## 找到它画在哪里

你在 loommux 里每交一格，醒来那一页的第一行都是元信息。预估比实际大得离谱时，那一行多出两项：

.. code-block:: text

   Out[5] · 25.6 s · 预计 320 s · 估大了 12 倍:

现在要大过三倍才说。假设大家觉得太宽，两倍就该说。从看得见的字找起：

.. code-block:: console

   $ rg -n '估大了' src --glob '!*.json'

画它的一行在 ``src/loommux/observer/page.py``。打开它，三倍写在文件开头，叫 ``_OVERESTIMATE``：

.. literalinclude:: ../../src/loommux/observer/page.py
   :language: python
   :start-after: type Reason = Literal
   :end-before: # 这几种状态没有输出可画

先别改。

## 先写测试，看它红

测试放哪里，问一句：这条约定坏了，该去改谁？该改 ``observer/page.py``，所以住 ``tests/observer/test_page.py``：目录跟着包，文件跟着模块。在它末尾加一条，函数名就是那条约定：

.. code-block:: python

   def test_an_estimate_more_than_twice_too_long_is_written_beside_how_long_it_took() -> None:
       woke = Wakeup("reached", timed("ok", started=0, finished=25.6), done_within=64, written=WRITTEN, since=T0)
       assert repr(woke).splitlines()[0] == "Out[3] · 25.6 s · 预计 64 s · 估大了 2 倍:"

``timed``、``WRITTEN``、``T0`` 都是手边现成的。跑之前先估它要几秒：这个文件只调函数，不起 kernel。

.. code-block:: console

   $ just t tests/observer/test_page.py

四秒上下，多半是启动。新的一条红了，红的理由正是那条约定：

.. code-block:: text

   AssertionError: assert 'Out[3] · 25.6 s:' == 'Out[3] · 25.... s · 估大了 2 倍:'

没有红过的测试，还不知道它认不认得出错，所以先写它，再改代码。

## 改代码

把 ``_OVERESTIMATE`` 从 3 改成 2，再跑同一条命令。

新的一条绿了，另一条红了：``test_a_far_overestimate_is_written_beside_how_long_it_took``。它原来守着“差得不多的不写”，举的例子是预计 70 秒、实际 25.6 秒，两倍多，不到三倍。
一条旧测试红了，先问它守的约定还要不要：不该变的，去改代码；真的变了，才改测试。这里正是我们要变的那一条，把那个 ``(70, 25.6, WRITTEN)`` 里的 70 改成 50，再跑，全绿。

## 同一条约定还写在哪里

.. code-block:: console

   $ rg -n '三分之一|三倍' src tests docs/explanation docs/reference --glob '!*.json'

有一条是旅程那边说自己的预算，与这里无关。其余几处，各有各的读者：

* ``docs/reference/spec.rst`` 说准确的含义，``docs/explanation/waiting.rst`` 说为什么。真的要改时，先改这两处，与代码同一个提交。这次跳过。
* ``observer/page.py`` 里的注释与 docstring，写给改代码的人；``tests/observer/test_page.py`` 里刚才改过数字的那一条，上面的注释也还说着三分之一。改了数字、没改旁边的话，
  下一位先信的是那句话。这次也跳过。
* ``observer/waiting.py`` 里 :func:`loommux.cell` 的 docstring，写给用的人。它一处写，几扇门都读，改它会牵动别的文件，动手试一下：把“估大了三倍以上”改成“估大了两倍以上”，再跑

  .. code-block:: console

     $ just t tests/cli/test_cli.py -k generated

  红了，``FAILURES`` 那一段只有一句：``help.json 过时了：跑 just generated``。命令行的帮助从随包的那份文件读，它照 docstring 生成。照它说的做，再跑一遍，绿了：

  .. code-block:: console

     $ just generated
     $ just t tests/cli/test_cli.py -k generated

## 真要提交的话

这一节只是说给你听，这次不用做。

* 跑答得出“我动的这一处，可能碰坏什么”的那几条，不用跑全部。这里是上面那两个文件；拿不准，跑这一家（``just t tests/observer``）或整个单元层（``just t``），都是十秒上下。
* 提交说明写为什么这样改、跑了什么、没跑什么：:ref:`贡献指南::提交`。
* ``just check`` 是整个验收，两分钟上下，收桌、推送、发布之前跑一次就够，不用每次提交都跑。

想亲眼看见改过的样子，用 ``just serve`` 另起一个守护进程。你手上的 kernel 用的是日常那个守护者启动时留下的代码，在里面 ``import loommux``，看到的还是旧的
（:ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`）。

## 撤销

.. code-block:: console

   $ git restore src/loommux/observer/page.py src/loommux/observer/waiting.py src/loommux/help.json tests/observer/test_page.py
   $ git status --short

那四个文件都不在列了，就和来的时候一样。

## 接着读什么

* 真的要改一个话题：:ref:`贡献指南::先读什么` 的那张表，找到它那一行，读那一行指的设计。
* 要加一条测试，要夹具、要真 kernel 的也在里面：:ref:`write-a-test::写一条测试`。
* 想知道测试为什么这样分、这样判：:ref:`loommux 的测试：分几层、怎样判、什么时候跑什么`。
