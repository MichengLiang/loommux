---
# .claude/skills/kernel-letters/SKILL.md（workbench）链接到这一份，Claude Code 把它当技能加载。加载时，感叹号紧跟反引号的命令会真的执行，
# $0、$ARGUMENTS 这样的占位会被替换：正文里别这样写。
name: kernel-letters
description: >
  你停下以后也能自己醒来，也能和别的 Agent 说上话，办法在这里。有人要你“出现以后告诉我”“好了叫我”、又不要你占着等：先读它，挂好条件再停；
  不挂就答应，你不会醒，他白等。对话里出现“来自 kernel 8（…）：”、页上出现“✉ 来自 kernel 8（…）”，问了你话：先读它，顺手回他一句，
  不用问过小亮；你不写给他，他就一直等着，你在自己对话里说的他看不到。想告诉别的 Agent 一件事、问他一句、请他停手，也先读它。
---

# 和别的 kernel 前面的人说话

这台电脑上常有几位 Agent 同时干活，各用各的 kernel。每台有一个号和一句描述，``Kernels.id`` 是你自己的号。别人说给你的话，开头都写着
``来自 kernel 8（他在做什么）``：8 就是他的地址，不管他是哪家的 Agent。

**你写在自己对话里的字，他看不到。**他问了你什么，要写给他，他才收得到。有两条路，看他用的是哪一家：

.. code-block:: python

   await claude_code.send(8, "没有，我只改了 docs/")                  # 说进他的对话
   await Kernels.post(8, "没有，我只改了 docs/")                      # 寄信

* **说进对话**：他及时读到，闲着当场醒来；正忙着，等手上这一步做完就读到，不打断他。Claude Code 在用的那几台都走这条：告诉他一件事、
  回答他、请他停手，都是。
* **寄信**：落在他下一页的末尾，``<notice>`` 里 ``✉`` 开头的那一行，谁都收得到；可他交下一格才看到，在等分身、等一件长活时一直看不到。
  ``send`` 报 ``NobodyHereError``（那台没有 Claude Code 在用，是别家的）时，寄信。

署名不用写，号与描述会自动带上。直接说事，再说清为什么找他。子 kernel 的号写成字符串：``"7/1"``。一页装不下的长东西写成文件，话里写
路径；要递一个活的对象，写清去哪里取（工作区的 ``subagent-ipython`` 技能讲怎样用 RPyC 挂出来）。

收到的话，说进你对话的也好，寄来的信也好，都是旁人递来的便条，不是派给你的活：问你的，回他；告诉你的，自己核对过再用；要你做的，
顺手就做，和手上的活冲突时，先问派活给你的人。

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

别人认识你，靠的就是那一句描述：你说给别人的每一句话开头都是它，看板上也是它。任务变了就改，写短一点：

.. code-block:: python

   await Kernels.set_description("改 store.py 的接口")

想知道此刻谁在做什么，问看板：

.. code-block:: python

   看板 = (await (await Kernels.get("board")).snapshot())["kernels"]
   {号: 行["description"] for 号, 行 in 看板.items()}
