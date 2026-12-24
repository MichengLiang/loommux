# 028 post_run_cell 收到 None 时 Watches._cell_ends 报错，_running 不复位

:发现: 2026-12-09，小汤，审读 loommux#026 的背对背推导时照伙伴的发现复现
:代码版本: ``05c3916``
:性质: 缺陷
:影响: 中断落在 IPython 的 _run_cell 输入转换里时，这一格的输出多一段 AttributeError 回溯；之后在两格之间结束的监视可能早一格退场
:涉及: ``src/loommux/in_kernel/watches.py:286-288``

## 现象与复现

同步的格子在 IPython 的 ``_run_cell`` 里做输入转换时被中断，这一格的输出多出一段 ``Watches._cell_ends`` 的回溯。子 kernel 里把那一次
转换拖慢（只拖 ``_run_cell`` 调的那一次）：

.. code-block:: python

   ip = get_ipython()
   original = ip.transform_cell
   @functools.wraps(original)
   def slow(*args, **kwargs):
       if threading.current_thread() is threading.main_thread() and sys._getframe(1).f_code.co_name == "_run_cell":
           time.sleep(0.8)
       return original(*args, **kwargs)
   ip.transform_cell = slow

   # 外面：submit("print('body ran')")，0.3 秒后 interrupt()

.. code-block:: text

   Error in callback <bound method Watches._cell_ends of Watches()> (for post_run_cell), with arguments args (None,),kwargs {}:
   …
   KeyboardInterrupt:
   During handling of the above exception, another exception occurred:
   …
   File ~/workbench/projects/loommux/src/loommux/in_kernel/watches.py:287, in Watches._cell_ends(self, result)
   --> 287     if threading.current_thread() is threading.main_thread() and result.info is not None and result.info.store_history:
   AttributeError: 'NoneType' object has no attribute 'info'

（这一格随后停在 running，那是 loommux#026。）

## 原因

IPython 9.19.1 的 ``run_cell`` 在 ``finally`` 里触发 ``post_run_cell``，``_run_cell`` 还没交回结果就被打断时，传的是 ``None``（读源码，
复现与之相符）。``Watches._cell_ends`` 直接读 ``result.info``。它抛错时 ``self._running = False`` 没有执行：之后在两格之间结束的监视被
当成“这一格里结束的”，早一格退场（``watches.py:271``，推断，没有单独测）。

## 修复要守住的

* ``post_run_cell`` 收到 ``None`` 时不报错；这一格照样算结束，``_running`` 复位。
* 在两格之间结束的监视照旧留给下一格。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/028-watches-cell-ends-none.rst``）

``src/loommux/in_kernel/watches.py`` 的 ``_cell_ends`` 收到 ``None`` 时照样算这一格结束，不再读它的 ``info``。同挂在 ``post_run_cell`` 上的
``quiet.forget``、``underscore.leave`` 本来就接得住，注解与注释写成实际的样子。

正文里推断的后果没有发生（2026-12-14 实测，IPython 9.19.1）：中断落在 ``_run_cell`` 的输入转换里时 ``pre_run_cell`` 还没触发，``_running`` 本来就是 ``False``，
之后在两格之间结束的监视照旧留给下一格。坏处只是那一格多出几十行内部回溯。

新增 ``tests/test_reply.py`` 的 ``test_an_interrupt_inside_ipythons_own_transform_shows_nothing_of_the_insides``：开机文件让 ``_run_cell`` 调的那一次转换停在门上，
中断它；输出里没有内部回溯，以那句中断结束，两格之间结束的监视留给下一格。
