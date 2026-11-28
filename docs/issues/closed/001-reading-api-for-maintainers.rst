# 001 阅读文档的 API 一节里有给维护者的话与检查器的标注

:发现: 2026-11-28，小汤在 kernel-wait 标准化时读 reading.txt
:代码版本: ``0519a08``
:性质: 愿望
:影响: Agent 读这一页时多读几句打不开的出处与一长串标注，注意被占

## 现象

``docs/reading.txt`` 是用 kernel-wait 的人与 Agent 动手之前读的那一页（改名为 loommux 以后，Agent 用它之前读的就是它），
API 一节从 docstring 拼来。拼进来的几条 docstring 里有给读源码的人的指路，读这一页的人不会去翻：

* ``kernel_wait.waiting.cell``、``look`` 与 ``kernel_wait.watches.Watches.start`` 写着
  “``docs/explanation/design.rst`` 的‘格子头：提交与等待写在一起’”“……的‘交付’”这样的出处；
* ``cell`` 写着“醒的规则见 :func:`cell_settled`”，而 ``cell_settled`` 不在这一页的 API 里；
* ``Kernel`` 的命令签名带着检查器用的标注，例如
  ``submit(source: Annotated[str, MinLen(1), Title('代码'), Language('python')], full_output: Annotated[bool, Title('完整输出')] = False)``，
  读的人要的只是 ``submit(source: str, full_output: bool = False)``。

复现：``uv run --package kernel-wait docparts reading poc/kernel-wait`` 以后读 ``docs/reading.txt`` 的 API 一节
（截至 kernel-wait ``0519a08``）。

## 原因

docstring 有两种读者：读源码的维护者（出处对他有用）与读阅读文档的使用者（出处是一句打不开的话）。前三处是写给前者的话
进了后者的页。签名里的 ``Annotated`` 是 Hypermorph 声明处说话的写法（标题、文法、约束），griffe 静态读源码时原样交出。

## 修复要守住的

* 阅读文档 API 一节里的每一句，读的人不翻别的文件也用得上（docparts《阅读文档对它的读者做什么》）；给维护者的出处若要留，
  留在源码注释里，不在 docstring 里。
* 醒来的规则若要在这一页上说清，把 ``cell_settled`` 也拼进来，或者在 ``cell`` 的 docstring 里直接说出三条规则。
* ``Annotated`` 在声明处照旧（检查器、help 与远程描述靠它）；签名显示得干净，要么在 docparts 拼装时把 ``Annotated[T, …]`` 显示成
  ``T``（那是 docparts 的事，记录寄过去），要么接受它。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/001-reading-api-for-maintainers.rst``）

阅读文档 API 一节里给维护者的出处挪进源码注释：Wakeup、cell、look、Kernel.recycle、Watches.start、speaker 的 docstring 不再写
“docs/explanation/design.rst 的……”“docs/reference/spec.rst 的……”，出处留在函数体或类前的注释里；Outputs 不再指向页外的
delivery.visible，而是说出看得见的字的规则；cell 不再“见 cell_settled”，三条醒的规则直接写在 docstring 里。daemon 的
recycle_after 与 set_recycle_after 不再用别名 Minutes，签名里写出 Annotated[int, Ge(1)] | None。签名里的 Annotated 不改：它本身可读、信息完整（类型、约束、标题都在），读这一页的人没有门槛；
“现象”第三条与“修复要守住的”第三条把它当成噪声，是借来的约束。寄出的 docparts#039 已由寄信人撤回（不做）。
