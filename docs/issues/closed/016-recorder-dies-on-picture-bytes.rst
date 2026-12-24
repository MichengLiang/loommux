# 016 带图的一格让记录线程死掉，此后这一生的历史不再写输出

:发现: 2026-12-02，小汤，小亮在守护者页面翻历史看不到图之后复现
:代码版本: ``2b0efe4``
:性质: 缺陷
:影响: 一格展示了 PIL 或 matplotlib 的图以后，这一生余下的每一格都不进历史：页面翻历史、Outputs[n]、history 命令都读不到
:涉及: ``src/kernel_wait/in_kernel/history.py:217-230、280-292``、``src/kernel_wait/web/e2e/pictures.spec.ts``

## 现象与复现

小亮 2026-12-02 在守护者的页面上翻历史：最新一格的图画得出来，翻回带图的那一格，输出是空的。

临时守护者（``kernel-wait serve --port 0``）上复现，kernel ``iso``，命令行交格子、``kernel NAME history`` 读历史：

.. code-block:: text

   交 print("a")、print("b")              → 历史 [(1, 1 段), (2, 1 段)]
   交 display(Image.new("RGB", (60, 30)))  （PIL）
   交 print("c")                           → 历史 [(1, 1), (2, 1), (3, None), (4, None)]

带图的第 3 格之后，第 3 格与纯文字的第 4 格都没写进历史；kernel 里 ``Outputs[1]`` 报“记录线程 5 秒没有回音”，线程列表里
没有 ``kernel-wait history``。matplotlib 的 ``plt.show()`` 同样。

## 原因

实测：kernel 里 PIL 图交给展示的 bundle 是 ``{'text/plain': str, 'image/png': bytes, 'image/jpeg': bytes}``。记录线程包在
``session.send`` 上，拿到的是打包之前的消息，图还是 ``bytes``；jupyter_client 打包发出时才编成 base64，所以守护者那一侧
（槽位、页面上最新一格）是好的。记录线程写库用 ``json.dumps``（``history.py:287``），碰到 ``bytes`` 抛 ``TypeError``；
``_Recorder.run`` 的循环没有接住（``history.py:217-230``），线程死掉，此后每一格都不再写。

端到端测试 ``pictures.spec.ts`` 交的是 ``display({... base64 字符串 ...}, raw=True)``，图本来就是字符串，绕开了这条路。

## 修复要守住的

* 库里一格的输出与 kernel 对象上的 ``output`` 是同一份（history.rst 已经这样写）：图是 base64 字符串，与线上相同。
* PIL 与 matplotlib 的图进历史：``history`` 命令、``Outputs.raw(n)``、页面翻回那一格都看得到图。
* 记录线程不因一条消息死掉；记不全时有人知道，不是悄悄地停。
* 端到端测试照真实的出图写法（PIL 或 matplotlib），不只手写 base64 的 bundle。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/016-recorder-dies-on-picture-bytes.rst``）

记录线程照线上的样子打包再翻译：load_ipython_extension 把这个 session 的 pack、unpack 交给记录线程，_translate 先把消息的 content
打包、解包一遍（header 不动，守护者那一侧反序列化时把其中的日期还原成 datetime），图因此是 base64 字符串，库里与 kernel 对象上是同一份。
记录线程不再因一条消息停下：翻译与写库各自接住异常，用环境的话（kernel_wait.notify）说一次哪一格的输出没记全、为什么，同一格只说一次，
接着处理下一条。设计在 docs/explanation/history.rst（约束一行、“完整输出从哪里来”、记录线程不停）。

新增测试（tests/test_history_outputs.py）：PIL 与 matplotlib 的格子进历史、存下的与 kernel 对象上的同一份、图是 base64 字符串、之后的
格子照常进历史；打桩让写库失败一次，环境的话说了“没记全”、下一格照常进历史。端到端 web/e2e/pictures.spec.ts 出图改用 PIL 的真实写法。
三条测试在修复前的 history.py 上都失败（端到端报 Object of type bytes is not JSON serializable），修复后通过。
