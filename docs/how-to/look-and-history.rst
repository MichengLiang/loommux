# 看一眼、翻历史、读输出

## 看一眼

.. code-block:: python

   seen = await loommux.look(build, "progress")

前台正在执行一格、交不进格子时，用它看 kernel 里面：一个变量、一张命名空间（``%who``）、一份体征。醒来那一页画的是这一眼，
交付的规矩同一格，格子头认 ``--full-output``、``--wait``、``--silence``。这扇门是用来看的：在这里写死循环，只能重启。

## 翻这一生的历史

.. code-block:: python

   await build.history()                       # 每一格的输入与完整输出
   await build.history(3, 5)                   # In[3] 到 In[5]
   await build.history(ticket="cell-7")        # 被后来的格子覆盖了的那一格
   await build.contents()                      # 一格一行，不带输出：格子号、状态、起止时刻、代码的第一行

每一格还带着状态、错误、起止时刻与环境在这一格说的话；一格里用 ``run_cell`` 再执行的一格这几样为空，输出也归外面那一格。格子多时先取
``contents``，看定哪一格再取那一格：``history`` 一次交回全部输出，一台用了一天的 kernel 有十几兆。

``cell`` 醒来时自己那一格已经被后来的格子覆盖，它会凭票号从这里取回，不用自己翻。历史随这一生，重启、回收、关掉守护者时
删掉；要留下，在那之前自己导出，格子里 ``get_ipython().history_manager.hist_file`` 说出库在哪里。

后台线程在起它的那一格结束以后才打印的内容，归到最近一次请求（后来的一格，或一眼）。要它留在起它的那一格，在线程里先调
``get_ipython().set_thread_parent(parent)``，``parent`` 是那一格里 ``get_ipython().get_parent()`` 取到的。

## 在 kernel 里读输出

kernel 的命名空间里有 ``Outputs``，切片、搜索都用 Python：

.. code-block:: python

   Outputs[7].splitlines()[-40:]
   [line for line in Outputs[7].splitlines() if "FAILED" in line]

醒来那一页说输出已省略时就这样读。读出来的照样按交付的规矩交到眼前，要整段就在读它的那一眼（或那一格）第一行写
``%%loommux --full-output``；前台正忙着，就看一眼去读，正在跑的那一格的末尾也读得到。一个监视的输出不在 ``Outputs`` 里，
读它是 ``await watches["名字"].output()``，规则相同。

``Outputs[7]`` 是看得见的字，一张图在那里是它的占位符（``<Figure size 640x480 with 1 Axes>`` 这样的 ``text/plain``）。图本身在
``Outputs.raw(7)`` 里：那一格原样的一串，字是 ``str``（带着转义码），图是 IPython 的 ``RichOutput``，会显示自己：

.. code-block:: python

   parts = Outputs.raw(7)
   parts[3]                                        # 作为最后一个表达式：那张图再显示一次
   [p for p in parts if not isinstance(p, str)]    # 这一格的每张图
   for p in parts:                                 # 整格照先后再放一遍，字带着原来的颜色
       print(p, end="") if isinstance(p, str) else p.display()

要裁一块细看，从 bundle 解出来：``PIL.Image.open(io.BytesIO(base64.b64decode(parts[3].data["image/png"])))``。

醒来条件里读 kernel 对象状态上的输出，用 ``loommux.as_text``：状态上的 ``output`` 是一串分段，不是字符串。

.. code-block:: python

   await loommux.wait(build, lambda state: "epoch 3" in loommux.as_text(state["output"]), timeout=600)
