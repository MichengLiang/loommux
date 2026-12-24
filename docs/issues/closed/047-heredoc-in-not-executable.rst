# 047 heredoc 的格子，In[n] 不能再执行，回溯里印的是占位名

:发现: 2026-12-15，小汤，与小亮谈一格出错以后怎样取回原文、在子 kernel 里试手感时
:代码版本: ``513e0aa``
:性质: 缺陷
:影响: 在格子里 exec(In[n]) 或 run_cell(In[n]) 重跑一格有 heredoc 的格子时 NameError；回溯里印着读的人没写过的占位名与注释行，edit_file 为此另写正则还原
:涉及: ``src/loommux/in_kernel/prelude/heredoc.py:77-90、195-211``、``docs/explanation/prelude.rst:95``

## 现象与复现

在一台 kernel 里交两格（2026-12-15，子 kernel 1/1 与 1/4，IPython 9.19.1）：

.. code-block:: python

   说明书 = <<NOTE
   一段很长的说明，第一段。
   NOTE
   print(说明书.upper().nonexistent)

那一页的回溯印的是转换以后的源码，读的人没写过这几行：

.. code-block:: text

   Cell In[1], line 6
         2 说明书 = __NOTE_1__
         3 # 一段很长的说明，第一段。
   ...

下一格：

.. code-block:: text

   In[1] 第二行       → '说明书 = __NOTE_1__'
   _i1 第二行         → '说明书 = <<NOTE'
   exec(In[1])        → NameError: name '__NOTE_1__' is not defined

原版 IPython 里 ``In[n]`` 是转换成纯 Python 的源码（``%time x`` 成了 ``get_ipython().run_line_magic(...)``），``exec(In[n])``
原样重跑那一格；有 heredoc 的格子在 loommux 里不行。2026-12-02 到 15 日的 Claude Code 会话记录里，格子源码写 ``exec(In[`` 8 次、
``exec(_i`` 2 次（没有分辨那几格里有没有 heredoc）。

edit_file 为回溯这一半写了补救：``.aktant/edit_ipython/edit_ipython/_error.py`` 用正则 ``\b__([A-Za-z]\w*?)_\d+__\b`` 把
回溯行里的占位名还原成 ``<<OLD``。

## 原因

heredoc 两步换掉正文（:ref:`生来就有的能力：prelude` 的“heredoc”）：输入转换把 ``<<NOTE`` 换成 ``__NOTE_1__``、正文留成注释，
AST 变换（``Fill``）再把这个名字换成常量。``In``、``_ih`` 是 ``history_manager.input_hist_parsed``，存的是第一步以后的源码；
名字只在第二步才有值，命名空间里没有它，所以单独执行 ``In[n]`` 找不到（实测）。回溯印转换以后的源码是 IPython 的行为，
prelude 的约束表记着，第二步正是为了让回溯里那一行短（读码与 prelude 的约束表）。

## 修复要守住的

* 有 heredoc 的格子，``exec(In[n])`` 与 ``get_ipython().run_cell(In[n])`` 执行的效果同那一格本身。
* 回溯里那一行仍是短的，行号不动（prelude 的两条约束）。
* ``_iN`` 仍是原文；``%who`` 不多列名字。
* 同一段正文仍是同一个名字（``Bodies.name``）。

## 方向

验过的一条：把 ``Bodies`` 里的名字与正文推进命名空间、记进 ``user_ns_hidden``（``shell.push(..., interactive=False)``）。
2026-12-15 在子 kernel 1/4 里手动推了一次：``exec(In[1])`` 得到原来的值，``%who_ls`` 不列 ``__T_1__``。正文本来就在
``Bodies`` 里多留着一份，推进命名空间不多占内存。没验的：推的时机（每次输入转换给出新名字时推，还是 ``Fill`` 换常量时推）
与 ``%reset`` 以后怎样，修的时候定。

否掉的一条：把命名空间里的 ``In``、``_ih`` 换成 ``input_hist_raw``，让 ``In[n]`` 就是原文。``In`` 存转换以后的源码有它的
用处（``exec(In[n])``），原文 IPython 已经放在 ``_iN``；2026-12-15 小亮与小汤谈过以后，取回原文改为在
《关于Ipython工具的思考与践行》里教 ``_iN``（workbench 根仓库），不改 ``In``。这份记录只修 ``In`` 自己的那条用处。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/047-heredoc-in-not-executable.rst``）

正文的名字也放进 ``builtins``（``in_kernel/prelude/heredoc.py`` 的 ``load_ipython_extension``），``exec(In[n])`` 找得到它。没有照“方向”里试过的那条推进
命名空间：``%reset -s`` 清空命名空间、留着 ``In`` 以后会找不到，``exec`` 到另一个字典里也找不到；``builtins`` 两样都成立，``%who`` 本来就不列它。
回溯里仍印短的占位名，那是 prelude 的约束，没有动，``edit_file`` 里还原它的正则照旧要。

新增测试：``tests/in_kernel/test_heredoc.py`` 一条，先红过：``exec`` 到另一个字典、``%who_ls`` 不多列、``%reset -sf`` 以后仍能重跑。
