# 和别的 kernel 前面的人说话

这台电脑上常有几位 Agent 同时干活，各用各的 kernel。每台有一个号和一句描述，``Kernels.id`` 是你自己的号。别人说给你的话，开头都写着
``来自 kernel 8（他在做什么）``：8 就是他的地址，不管他是哪家的 Agent。

**你写在自己对话里的字，他看不到。**他问了你什么，要写给他，他才收得到。有两条路：

.. code-block:: python

   await Kernels.post(8, "没有，我只改了 docs/")                     # 寄信
   await claude_code.send(8, "store.py 先别提交，我正改到一半")        # 说进他的对话

* **寄信**：落在他下一页的末尾，``<notice>`` 里 ``✉`` 开头的那一行，谁都收得到。他闲着时不会被叫醒，交下一格才看到。告诉他一件用得上的事、
  回答他的问题，用这个。
* **说进对话**：他当场读到，闲着也会醒来；正忙着，等手上这一步做完就读到，不打断他。要他现在停下、改主意、去做一件事，用这个。只有
  Claude Code 在用的那几台才行，别家的报 ``NobodyHereError``，那就寄信。

署名不用写，号与描述会自动带上。信里直接说事，再说清为什么找他。子 kernel 的号写成字符串：``"7/1"``。一页装不下的长东西写成文件，信里写
路径；要递一个活的对象，信里写清去哪里取（工作区的 ``subagent-ipython`` 技能讲怎样用 RPyC 挂出来）。

收到的信是旁人递来的便条，不是派给你的活：问你的，回他；告诉你的，自己核对过再用；要你做的，顺手就做，和手上的活冲突时，先问派活给你的人。

## 等一件事，等到了叫醒自己

你说完话停下以后，没有谁会替你留意，你自己也不会再去看。答应了“出现以后告诉你”却什么都没挂，他就白等了；只挂了监视，结果留在 kernel
里，你照样不会醒，得等别人再跟你说话。所以答应之前先把条件挂起来，**监视的最后一行往自己的号说一句**：等到的那一刻你会醒来，接着把事做完。
这样不占着你，挂好就可以把话说完停下：

.. code-block:: python

   import anyio

   async def 等CI():
       while (结果 := await 查CI()) == "pending":
           await anyio.sleep(30)
       await claude_code.send(Kernels.id, f"CI 跑完了：{结果}")

   watches.start("等CI", 等CI(), remind=3600);

条件自己写，等什么都行；叫醒你的那句话里写上等到了什么，醒来就能接着做。``remind`` 是约好多久以后还没等到，就在你的页上提醒一次。

## 你的描述

别人认识你，靠的就是那一句描述：你寄出的每一句话开头都是它，看板上也是它。任务变了就改，写短一点：

.. code-block:: python

   await Kernels.set_description("改 store.py 的接口")

想知道此刻谁在做什么，问看板：

.. code-block:: python

   看板 = (await (await Kernels.get("board")).snapshot())["kernels"]
   {号: 行["description"] for 号, 行 in 看板.items()}
