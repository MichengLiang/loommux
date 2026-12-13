# 一格的输出：一串分段，各扇门各取所需

一格的输出不只有文字：``display`` 出来的图、``plt.plot`` 画的图，与它前后打印的字按先后排成一条线。这一篇说这条线存成什么样，
每扇门怎样从同一份原始数据里取自己读得了的那一种：经 MCP 干活的 Agent 看到图，只有 Bash 的 Agent 读到文字，人在浏览器里看图。


## 约束

下面每一条都出自实测、源码或协议的文档，推出的形状由它们推出。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - Jupyter 的展示消息（``display_data``、``execute_result``）带一个 MIME bundle：同一个对象的几种表示，前端挑自己画得了的那一种
       （jupyter_console 有图像处理器时画图，不再打印 ``text/plain``）。实测：``plt.plot`` 的图是约 30 KB 的 ``image/png`` 加
       ``text/plain`` 的 ``<Figure size 640x480 with 1 Axes>``；PIL 图一个 bundle 同时有 PNG 与 JPEG；只有 ``image/png`` 的 bundle
       没有 ``text/plain``
     - 有图的展示是线上的一个位置，存它交来的整个 bundle；挑哪一种表示是读的那一方的事
   * - 一格的消息按到达的先后排成一条线：一段字、一张图、又一段字
     - 存的是一串按到达顺序的分段，先后就是列表的次序，不另记
   * - 模型的消息协议都是按先后排的块：Claude Messages API 的 ``content``、OpenAI Responses 的 ``input_text`` 与 ``input_image``、
       Gemini 的 ``parts``、MCP 工具结果的 ``TextContent`` 与 ``ImageContent``。文字一块，图一块，图是 base64 加 MIME 类型；位图收
       PNG、JPEG、WebP 与 GIF（动图怎样对待各家不同）。SVG 是一段 XML，HTML 是一段标记，都不是位图
     - 交给模型的那一页只在模态切换处分块：连续的文字合成一块，有位图的展示切成一个图片块
   * - 不带位图的展示很常见，而且一条接一条：DataFrame 的结果带 ``text/html``；``rich.print`` 与 rich 的日志每调一次是一条带
       ``text/html`` 的 ``display_data``，五十行日志就是五十条（实测）。哪一扇门都不读这些 HTML。Hypermorph 每次提交把整个列表
       走一遍：一个列表长到 6000 项时每次提交约 12 毫秒，一项一项长上去累计 46 秒，占着守护者的事件循环（实测）
     - 只有带位图的展示自成一段；不带位图的展示与今天一样取 ``text/plain`` 加一个换行，并进文字。存储里的段界就是模态的边界
   * - 怎样看一张图是看的人自己定的：在 kernel 里裁哪一块、缩到多大、要不要原图（``.aktant/look_ipython`` 的 ``box`` 与
       ``budget``），``display`` 出来的就是要看的那一张。收不收、缩不缩是宿主自己的规矩（Claude Code 会把图缩到模型的尺寸以内，
       含图的结果另有它的上界；Anthropic 没有 OpenAI 那样的 ``detail``）
     - 交付原样转交：不缩、不压、不带 ``detail``，不为宿主的规矩另设上界；宿主拒收时，那一句错误原样到读的人眼前
   * - 文字会涌进大段噪声，二十万字整段交出去，读的人的注意就被它占满；图一张一张的，是写代码的人自己 ``display`` 的
     - 交付的上界只数文字（:ref:`交付 <交付：产出原样，交到读的人眼前那一次有上界>`）
   * - Hypermorph 的追加声明挂在并集的字符串那一支上也兑现：``list[Annotated[str, UpdateMode("append")] | Display]`` 的末段是字时，
       接着长推导成 ``append /output/k``，只带新长出的一截；新一段推导成 ``append /output``（实测，本地与远端客户端都解得出）。
       ``contract`` 不认识 Hypermorph（:doc:`architecture`）
     - 分段的类型在 ``contract`` 里是朴素的 ``str | Display``；Hypermorph 的注解由 ``keeper/state.py`` 包在字符串那一支上
   * - IPython 现成的回看各缺一样：``Out[n]`` 只有表达式的值；``%%capture`` 要事先写，接住的文字与展示分在两处，先后丢了（实测：
       先打印、再 ``display`` 一张图、再打印，``stdout`` 是两行字，图单独在 ``outputs`` 里）；``history_manager.outputs`` 按先后存
       类型与 bundle，在 ipykernel 里收不全（:ref:`约束 <这一生的输出：历史与 Outputs::约束>`）
     - 回看一格由 ``Outputs`` 照先后交出分段，图段用 IPython 自己的 ``RichOutput``
   * - ``obj?``、``obj??`` 的说明由 IPython 的 ``show_in_pager`` 钩子交出；ipykernel 把它写成 ``execute_reply`` 的 ``payload``（``source`` 为
       ``page``），不经 IOPub，Jupyter 的前端放进 pager。loommux 的翻译器在 shell 通道上只读回复的状态，记录器只记 IOPub：实测
       ``watches?`` 交回空的一页，``help(Kernels)`` 照常（loommux#014）。终端里的 IPython 没有 pager 时把说明直接打印出来
     - ``?`` 的说明在 kernel 里变成普通的输出流：不经守护者另读一份 payload，kernel 对象、这一生的历史与 ``Outputs`` 照常拿到同一串
   * - ipykernel 的 ``init_environment`` 在构造 shell 时改写 ``os.environ``：``FORCE_COLOR=1``、``CLICOLOR_FORCE=1``、``CLICOLOR=1``、
       ``TERM=xterm-color``、``PAGER=cat``、``GIT_PAGER=cat``，早于 ``--ext`` 的扩展与开机文件；``IPythonKernel.shell_class`` 不是可配置的
       特性，关不掉。kernel 里起的子进程都继承它们：经管道读输出时，uv、ruff、pytest、Node、tsc 与 Python 3.13 的回溯都带 ESC，去掉前三项
       就干净（loommux#023 实测）。工作区里三个项目为它各自代偿过（kiteline#085、Hypermorph#162、benchglass#009）
     - 强制颜色是写给 notebook 前端的方言，交给子进程，管道里的机器输出也被写成了它：kernel 的环境里不留
   * - 不赋值的 ``!cmd`` 经 pexpect 跑在 pty 里：程序看见终端，自己上色（没有 ``FORCE_COLOR`` 时 ``!pytest`` 照样带颜色）；没有
       ``PAGER``、``GIT_PAGER`` 时 ``!git log`` 进了 less，一直等到被杀（loommux#023 实测）
     - 要颜色的地方本来就有颜色；分页要关，理由与 ``?`` 的说明直接打印相同：读的一方没有键盘
   * - kernel 起来以后，环境里还有 ipykernel 别处设的 ``MPLBACKEND``、``PYDEVD_USE_FRAME_EVAL``，开机文件也会有意加变量、改 ``PATH``
       （loommux#023 实测）
     - 只动 ``init_environment`` 写的那几项，不把环境整体还原成拉起时的样子


## 推出的形状

### 存：一串分段

一格（一眼、一个监视同样）的输出是一串分段，按到达的先后往后长：

* 字：标准输出与标准错误、不带位图的结果与展示（``text/plain`` 加一个换行，与原来一样；没有 ``text/plain`` 的不留字）、出错的
  回溯。原样，带着程序写的转义码（:ref:`读者把 Jupyter 消息译成事件`）。连续的字接在同一段末尾。
* 图：带着位图（``image/png``、``image/jpeg``、``image/webp``、``image/gif`` 至少一种）的展示，存它交来的整个 bundle（MIME 类型到
  内容），一个展示一段。

分段的类型是 ``str | Display``：字就是 ``str``，``Display`` 是只有一项 ``data``（那个 bundle）的记录。并进一串的那一下（末段是字就
接上，否则新起一段）、把一串派生成终端的原文、按模态归块与挑位图，这几条规则都在 ``contract`` 里各写一处：翻译器
（``contract/translator.py``）、kernel 对象、kernel 里的记录器与 ``Outputs``、醒来那一页都照它们。守护者的读者与记录器用的仍是同一份
翻译，所以 kernel 对象上的 ``output``（以及 ``glance_output``、每个监视的 ``output``）与这一生历史库里那一格的输出仍是同一串。

存的是原始数据，不翻译成任何一位读者的方言：不把图编成终端的转义序列，也不先挑一种表示。读的人有几种，挑法就有几种，
存的只有一份。

``obj?``、``obj??`` 的说明也是这一格的输出：人在 IPython 前敲 ``?`` 看得到说明，经 loommux 的读者也要看得到。kernel 里的扩展把
``show_in_pager`` 换成直接打印它的 ``text/plain``，像终端里没有 pager 的 IPython 那样；不分页，不等回答（Agent 没有键盘）。它于是
是标准输出上的字，归它所在的那一格或那一眼，按先后并进这一串，每一位读者照常读到。

### 子进程的环境：上不上色由程序定，分页写明

字里的转义码是程序自己写的：它看输出接的是不是终端，决定上不上色。kernel 的环境是守护者交给这一生的那一份
（:ref:`kernel 进程 <loommux 规格::kernel 进程>`），随这一生派生的每个进程继承下去，所以环境里不能替程序把这件事定死。
ipykernel 为 notebook 前端改写的六项是两个决定，理由不同，loommux 分开对待：

* 颜色：``FORCE_COLOR``、``CLICOLOR_FORCE``、``CLICOLOR``、``TERM`` 还原成拉起时守护者交来的样子（``/proc/self/environ``），那里
  没有的就去掉。上不上色于是真由程序定：``!cmd`` 跑在 pty 里，程序看见终端就上色，检查器照样画出 pytest 的红绿，Agent 那一页
  照样剥成看得见的字；经管道起的子进程（``subprocess``、plumbum、shellwork、``x = !cmd``）交回干净的文字，解析它的代码不必知道
  自己跑在 Jupyter 里。要颜色的在调用处说：``--color=yes``，或者只给那一个子进程设 ``FORCE_COLOR=1``。
* 分页：``PAGER=cat``、``GIT_PAGER=cat`` 由 loommux 自己写进去，不靠 ipykernel 恰好设了它们。``!cmd`` 跑在 pty 里，读的一方
  没有键盘，分页器会一直等下去。

这件事由 kernel 里第一批加载的扩展做：``init_environment`` 关不掉（:ref:`约束 <一格的输出：一串分段，各扇门各取所需::约束>`），
扩展在构造 shell 之后、开机文件与任何一格之前运行，中间那一刻的环境没有读者。它排在日志扩展之后，崩了有日志接着；排在守夜人
之前，守夜人派生进程时环境已经是这一份。开机文件在它之后执行，里面有意设的变量（包括 ``FORCE_COLOR``）照旧作数。

### 取：各扇门各取所需

一串分段有两种取法，都是 ``contract`` 里的函数：

* 终端的原文：图换成它的占位符，也就是那个展示的 ``text/plain`` 加一个换行（IPython 在终端里显示的就是它，例如
  ``<Figure size 640x480 with 1 Axes>``）；没有 ``text/plain`` 时写它带的位图的 MIME 类型，例如 ``<image/png>``。这正是今天的
  ``output`` 那个字符串，带着转义码。
* 块：只在模态切换处分开。连续的字合成一个文字块；每张图自成一个图片块，位图按 PNG、JPEG、WebP、GIF 的先后挑一种（PIL 图同时给
  PNG 与 JPEG，挑 PNG），不解码，GIF 是不是动图由宿主处置。每个文字块各自剥成看得见的字：回车只盖本块里的行，一张图把前后的字
  隔开。

各扇门：

* 终端（门上交回 ``text/plain`` 的三条路由、命令行）：那一页从终端的原文剥一次，与今天逐字相同。只有 Bash 的 Agent 与终端前的人
  读到的就是这一页；要看图，开浏览器。
* MCP 门：照块交出 ``TextContent`` 与 ``ImageContent``，图是 bundle 里的 base64 原样，MIME 类型照抄。那一页第一行的元信息并进
  第一个文字块，第一块是图时它自成一块；环境的话的信封同样并进最后一个文字块或自成一块。不交空的文字块。
* IPython：``Wakeup`` 显示时照块依次发出文字与图，所以托管它的那个 kernel 再经 MCP 交出去时，图一路到达读的人眼前；``repr``
  仍是终端那一页。
* 浏览器：kernel 的详情页把图画出来，历史里的也一样，字照旧画成终端输出。

``Wakeup.output`` 照旧是那一格终端的原文（``str``）；原样的一串分段另由 ``Wakeup.parts`` 交出。醒来条件里要读 kernel 对象状态上的
输出时，用同一个函数把它派生成终端的原文（规格里的公开名字），不要拿 ``in`` 去查一个列表：那样永远是 False，等到闹钟才醒。

### 交付：一格整段去留

交付的单位是一格（一眼、一个监视），不是一种模态：上界数这一格终端那一页看得见的字（占位符也算，它们本来就在那一页上），在 8,192
token 以内，这一格连字带图按先后整段交出；超了，整格换成提示语，图也在被换掉的那一格里。``--full-output`` 整格连图交出。没有另一份
给图的上界：图不是噪声的来源，宿主有它自己的规矩。

提示语照旧说清有多少、原文在哪、怎样一次读完；这一格有图时多说一句有几张图、怎样取回：一格指向 ``Outputs.raw(n)``（下一节），一眼
与监视不进历史，指向 kernel 对象上的原文与它们的 ``full_output``。

还在跑的那一格照旧只给最后几行进度，读的是终端那一页，图处是占位符。

### 回看：Outputs

``Outputs[n]`` 是 ``In[n]`` 那一格看得见的字：终端那一页的取法，图处是占位符，切片、搜索照旧是普通的 ``str``。``Outputs.raw(n)``
交回原样的一串分段：字是 ``str``，带着转义码；图是 IPython 的 ``RichOutput``，它带着 bundle（``.data``），会显示自己：

.. code-block:: python

   parts = Outputs.raw(12)
   parts[3]                                        # 一眼里作为最后一个表达式：那张图再显示一次
   [p for p in parts if not isinstance(p, str)]    # 这一格的每张图
   for p in parts:                                 # 整格照先后再放一遍，字带着原来的颜色
       print(p, end="") if isinstance(p, str) else p.display()

图要裁一块细看，就从 bundle 解出来交给 ``look``：``PIL.Image.open(io.BytesIO(base64.b64decode(parts[3].data["image/png"])))``。
这多半是文字超了上界、又忘了写 ``--full-output``，或者不想重跑一格（有副作用、结果没存进变量）的时候；平常写代码的人想看哪张就
``display`` 哪张。

历史库里那一格的输出存这串分段的 JSON（``output_history`` 的 ``output``）；``NULL`` 仍说这一格还没写下，空的一串说它什么都没打印。
记录器是这张表唯一的写者：结束以后迟到的输出，它从库里读回那一行，用 ``contract`` 里那一个并进的函数接上，再整行写回，不再靠
SQL 的字符串拼接（:ref:`这一生的历史`）。``Outputs`` 交回“库里的接上手里还没写下的”也用同一个函数，接缝处不会出现两段相邻的字。

### 出错

交付不解码、不改图，原样转交，自己没有什么会坏的地方。宿主不收（太大、格式不认）时报它自己的错，读的人看得见。任何一扇门在
取用时出了异常，包成那一次请求的错误交回（MCP 是工具错误，路由是 HTTP 的错误回答），守护者与 kernel 照常跑。


## 边界

* ``clear_output`` 与 ``update_display_data`` 仍不进输出：清空以后的输出接在清空以前的后面，展示句柄 ``update`` 出的新版本不在
  输出里。一格 ``display`` 了几张，读的人就看到几张。
* 展示消息的 metadata 不存：``IPython.display.Image(width=…)`` 写的显示尺寸不随图交出。要多大，在 kernel 里自己缩好再 ``display``。
* 不带位图的富表示（HTML、SVG、LaTeX）只留 ``text/plain``，与今天一样；``IPython.display.Image(url=…)`` 只发 ``text/html``，什么
  都不留。想把 SVG 当图看，在 kernel 里转成位图再 ``display``。
* 一格 ``display`` 上千张图，状态里的列表随之变长，每次提交的代价随列表长度长（:ref:`约束 <一格的输出：一串分段，各扇门各取所需::约束>`）。
* 只有 Bash 的 Agent 看不到图：终端那一页上是占位符。命令行的 ``history`` 与 ``snapshot`` 交的是原文，图是整段 base64。
* 检查器里，输出、一眼的输出与监视的输出按每一段自己的形状画（Hypermorph 的检查器认得并集，Hypermorph#157）：字是一块终端输出，
  图那一段是一条记录，里面的位图是 base64 原文。看图在 loommux 自己的页面上。
* Claude Code（2.1.333，实测）照先后收下交错的文字块与图片块，每张图之后自己插一行文字，写它把原图存在哪里；模型读到的就是
  这一串。只画在图上、不打印的随机数与颜色，haiku 照图读对了。别的宿主怎样排，看它自己的规矩。
* 子进程的环境只管 loommux 自己的 kernel。在真正的 Jupyter 里也会跑的库（kiteline 的 Node 子进程）照旧自己定子进程的颜色环境；
  解析机器输出的代码照旧在调用处钉住格式（``--color never``、``--output-format json``、tsc 的 ``--pretty false``）：同一段代码
  也跑在终端与门禁里，结论不该取决于环境。


## 考虑过、因何不取

**把图编成终端的内联图转义序列（iTerm2 的 ``OSC 1337 File=``），写进原来那个字符串。**输出仍是一个字符串，剥字的规则本来就丢掉它，
只读文字的人一个字都看不出变化。可存储因此写成了终端这一位读者的方言：MCP 与浏览器要图，都得从终端的写法里再拆回来。原始数据
是 Jupyter 交来的 bundle，终端只是取它的一种读法。

**每个展示都存整个 bundle（HTML、SVG 也成段）。**哪一扇门都不读它们；rich 的日志、DataFrame 一条一段，列表长到几千项，每次提交
的代价随之长（:ref:`约束 <一格的输出：一串分段，各扇门各取所需::约束>`）。段界照模态切就够了：有位图的成段，其余与今天一样并进字。

**照 nbformat 一条消息一个元素，不合并文字。**一格每秒打印一行，状态里就一秒多一个元素；Hypermorph 的追加声明挂得进字符串那一支，
连续的字接在同一段末尾就够。

**文字照旧一个字符串，图另存一张表，记它在字符串里的偏移。**先后这一件事存了两份，两份对不上时谁都说不清哪一份对；历史库也要多
一张表。

**分段写成一个记录 ``{text, data}``，或带判别键的几种记录。**``contract`` 要不认识 Hypermorph，追加的注解就只能挂在 ``keeper`` 包在
外面的那一层；记录的成员定义在 ``contract`` 里，追加的声明挂不上去（声明本身 Hypermorph 是兑现的，写在 ``NotRequired`` 里也一样，
Hypermorph#155）。``str | Display`` 让字就是字，``Outputs.raw`` 交回的也是同一个形状。

**终端那一页与块一样按块剥字。**一行进度以回车结尾、紧接着一张图时，整串剥一次是 ``<Figure …>`` 另起一行，按块剥会把占位符粘在进度
那一行后面（实测）。终端那一页从终端的原文剥一次，与今天逐字相同。

**图转交展示时写的 ``detail``，或别的 metadata。**看哪一块、多大，是看的人在 kernel 里定好的；``detail`` 是 OpenAI 一家的说法，
Anthropic 没有。替读者转交一个它的宿主不认的字段，是借了别人的约束。

**给图另设一份上界（张数、字节、按像素估的 token）。**图是写代码的人自己 ``display`` 的，几张就是他想看几张；太大时宿主自己缩或
报错，错误照样到读的人眼前。

**SVG 在交付时转成位图。**SVG 是一段文字，主流的模型协议吃的是位图；想把它当图看，在 kernel 里自己转成位图再 ``display``。

**文字超了上界时，文字换成提示语，图照样交出。**交付的单位是一格，不是一种模态；按模态各自去留，图就成了另一条通道，提示语之后
的图也没有了原来的位置。整格去留，``--full-output`` 一次交出全部。

**``Wakeup.output`` 改成一串分段。**几十处读它的地方（醒来条件、断言、门上的那一页）要的都是终端的原文；原样的一串另由
``Wakeup.parts`` 交出。

**照 ``%%capture`` 让写代码的人事先声明要接住哪一格。**事后补不上，接住的文字与图又分在两处；每一格本来就记在这一生的历史里。

**守护者的翻译器读 ``execute_reply`` 里的 page payload，交进那一格的输出。**醒来那一页看得到，可这一生的历史与 ``Outputs`` 由 kernel
里的记录器写，它只记 IOPub：同一份说明一处有、一处没有。在 kernel 里把它变成输出流，存的仍是一串。

**像 loommux 0.4 那样另设 ``NO_COLOR=1``、``PY_COLORS=0``。**那是反方向的强制：替程序决定了读的人不要颜色。``!cmd`` 在 pty 里本来
有的颜色也没了，检查器画不出 pytest 的红绿；调用处有意设 ``FORCE_COLOR`` 时两者冲突，Node 每次启动都警告（kiteline#070）。
kernel 的环境不替程序挑颜色，哪一边都不挑。

**环境不动，只在文档里写明这六项。**每一个经管道读输出的地方都得自己知道 Jupyter 的这件事、自己钉格式，工作区里已经有三个项目
各撞了一次。设置放在大家都要经过的路上，错了就在那里撤掉。

**另写一个 kernel 类换掉 ``shell_class``，让 ``init_environment`` 不写颜色。**改写根本不发生，可 loommux 要为这一件事取代 ipykernel
的 ``IPythonKernel``，与它的类结构绑在一起。扩展比开机文件与任何一格都早，中间那一刻没有读者；``?`` 的说明也是这样从
notebook 前端的做法里收回来的。

**把环境整体还原成 ``/proc/self/environ``。**会冲掉 ``MPLBACKEND`` 与开机文件有意加的变量（:ref:`约束 <一格的输出：一串分段，各扇门各取所需::约束>`）。

**分页那两项也还原。**守护者那里多半没有它们，还原以后 ``!git log`` 卡住。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 存整个 bundle，读的一方挑表示
     - Jupyter 消息协议与 nbformat 的 ``outputs``；jupyter_console 的图像处理器
     - 一个展示是同一个对象的几种表示；画得了图就不再打印 ``text/plain``
   * - 只在模态切换处分块
     - Claude Messages API 的 ``content``、OpenAI Responses、Gemini 的 ``parts``、MCP 的工具结果
     - 按先后排的文字块与图片块，图是 base64 加 MIME 类型
   * - 回看一格的分段
     - IPython 的 ``RichOutput``、``CapturedIO`` 与 IPython 9 的 ``HistoryOutput``
     - 会显示自己的展示对象；照先后存类型与 bundle
   * - 上不上色由程序看输出是不是终端来定，使用者在一次调用上用环境变量改它
     - ``isatty`` 的惯例；https://no-color.org 、https://force-color.org 、https://bixense.com/clicolors/
     - ``NO_COLOR``、``FORCE_COLOR``、``CLICOLOR_FORCE`` 是使用者对一次调用说的话，不是宿主替所有子进程定的默认
