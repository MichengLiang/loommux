# 042 门禁的指纹没算上旅程读到的 notifications：改了它，门禁会说已经通过

:发现: 2026-12-14，小汤，设计测试体系时用 strace 看测试读了什么
:代码版本: ``55a035f``
:影响: 改 .aktant/notifications 以后跑门禁的人：只得到一行“未重跑”，旅程其实没有验过它
:涉及: ``pyproject.toml``、``tests/test_story.py``

## 现象

旅程（``tests/test_story.py``）把体征装进每个 kernel，体征的 ``api.py:62`` 写着 ``import notifications``。2026-12-14 用 ``strace`` 看整个测试
车道，它确实打开了 ``.aktant/notifications/notifications/__init__.py``。

门禁的指纹里没有这个目录：

.. code-block:: text

   指纹的树：.aktant/lectern、.aktant/vitals_ipython、playground/Hypermorph、playground/quandian、projects/docparts、
   projects/loommux、projects/quire、projects/testguards、scripts/asciidoctor-heading-include

## 原因

``[tool.docparts] inputs`` 写了 ``.aktant/vitals_ipython``，没有写它导入的那一个；从 loommux 出发走锁里的依赖，也走不到它。体征是按路径装载的，
不是依赖，所以它再依赖谁，锁里看不出来。

指纹不会变是读代码与上面这份清单得出的，没有真的改它再跑一遍。

## 修复要守住的

* ``inputs`` 补上 ``../../.aktant/notifications``。
* 下一次再漏，要有东西说出来，不靠人记得：见 loommux 的测试体系那一份愿望里的“条件看得全”。
