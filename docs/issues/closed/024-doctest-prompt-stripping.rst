# 024 IPython 9 的 doctest 提示符剥离改写格子：cell magic 正文与字符串里的 >>> 被删

:发现: 2026-12-09，小汤，小亮转来 %%apply_patch 的上下文行以 >>> 开头时补丁失败
:代码版本: ``9963a0e``
:性质: 缺陷
:影响: Agent 写带 doctest 的文档与补丁时，内容被悄悄改写：补丁对不上，或写进文件的是删了提示符的那一份
:涉及: ``src/loommux/keeper/process.py:55-91``

## 现象与复现

在任何一台 loommux 的 kernel 里（IPython 9.19.1）看输入转换的结果：

.. code-block:: python

   tm = get_ipython().input_transformer_manager
   tm.transform_cell('%%apply_patch\n*** Begin Patch\n*** Update File: x.py\n@@\n     Examples\n     --------\n'
                     '     >>> f(1)\n     ... more\n-    1\n+    2\n*** End Patch\n')
   tm.transform_cell('doc = """\n    Examples\n    >>> add(1, 2)\n    3\n"""\nprint(doc)\n')

.. code-block:: text

   get_ipython().run_cell_magic('apply_patch', '', '*** Begin Patch\n*** Update File: x.py\n@@\n     Examples\n     --------\nf(1)\nmore\n-    1\n+    2\n*** End Patch\n')

   doc = """
       Examples
   add(1, 2)
       3
   """

补丁的两行上下文 ``     >>> f(1)``、``     ... more`` 到 ``%%apply_patch`` 手里成了 ``f(1)``、``more``，连表示上下文的那个空格
也没了，补丁对不上。普通 Python 格子里赋值的字符串同样被改：用 ``Path(...).write_text(...)`` 把一段带 doctest 的
docstring 写进文件，落盘的是删掉提示符的那一份，没有任何报错。``-``、``+`` 开头的行不匹配，不受影响。``%%bash`` 的 heredoc、
``%%writefile``、``%%apply_text_patch`` 的正文同理。

## 原因

IPython 的 ``TransformerManager.cleanup_transforms`` 依次是 ``leading_empty_lines``、``leading_indent``、``classic_prompt``、
``ipython_prompt``，在认出 cell magic 之前对整格执行（``IPython/core/inputtransformer2.py``，读源码）。IPython 9 把
``classic_prompt`` 换成 ``PromptStripper(doctest=True)``：只要有一行匹配 ``^\s*>>>``（缩进的也算），就剥掉整格每一行的
``>>>``、``...`` 前缀并 dedent；三引号字符串只有开头那一行在引号前只剩字符串前缀时才受保护，``x = """`` 这种不受
保护。来历是方便人往终端里粘贴 doctest（https://github.com/ipython/ipython/issues/15089，修复
https://github.com/ipython/ipython/pull/15110）；还开着的 https://github.com/ipython/ipython/pull/15386 改用分词器保护字符串，
保护不到 cell magic 的正文。

loommux 0.4 在拉起 kernel 时用一条 ``exec_lines`` 把 ``classic_prompt`` 与 ``ipython_prompt`` 从 ``cleanup_transforms`` 里摘掉，
理由是“Agent 交的是源码，不是粘贴的 REPL 记录”（workbench 的 ``projects/loommux-archive/src/loommux/kernel/launch.py:27-36``）。
重写以后这一条没有了，设计文档里也没有留下取舍（2026-12-09 对照 0.4 的策略表时发现，与 loommux#023 同一个根）。

## 修复要守住的

* cell magic 正文、普通 Python 字符串里以 ``>>>``、``...`` 开头的行原样到达，缩进不变。
* 格子头照旧在输入转换时化掉；``leading_empty_lines`` 与 ``leading_indent`` 照旧。
* 重启以后的那一生同样。
* 粘贴一段带 ``>>>`` 的 REPL 记录，得到看得见的 ``SyntaxError``，不是悄悄改写。

## 采纳

:采纳: 2026-12-09，小汤

要做：设计写在 docs/explanation/foreground.rst 的“交来的就是要跑的：不剥提示符”，约束表与“考虑过”各添一条。记录里没有留着的疑问：形状只有一条路（摘掉 classic_prompt 与 ipython_prompt），0.4 这样做过，上游 ipython#15386 保护不到 cell magic 的正文。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/024-doctest-prompt-stripping.rst``）

kernel 里新加扩展 ``loommux.in_kernel.verbatim``（``--ext`` 登记在 ``keeper/process.py``，紧跟 ``header``）：按身份从 ``input_transformer_manager.cleanup_transforms`` 摘掉 ``classic_prompt`` 与 ``ipython_prompt``，别的清理转换与格子头照旧。设计写进 ``docs/explanation/foreground.rst`` 的“交来的就是要跑的：不剥提示符”，规格写进 ``docs/reference/spec.rst`` 的“kernel 里”与“kernel 进程”。新增 ``tests/test_verbatim.py`` 一条（真守护者与 kernel）：``%%bash`` 正文里的 ``     >>> f(1)``、``     ... more`` 与赋值三引号字符串里的同一段原样到达，带格子头时同样，粘贴的 ``>>> 1 + 1`` 得到 ``SyntaxError``，重启以后同样。撤掉 ``--ext`` 时这条失败，交回的正是复现里的 ``f(1)\nmore``。
