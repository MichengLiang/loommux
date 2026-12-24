# 042 门禁的指纹没算上旅程读到的 notifications：改了它，门禁会说已经通过

:发现: 2026-12-14，小汤，设计测试体系时用 strace 看测试读了什么
:代码版本: ``55a035f``
:性质: 缺陷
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

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/042-inputs-miss-notifications.rst``）

``inputs`` 补上 ``../../.aktant/notifications``，连同 ``../shellwork``。

后一个是修的时候多照出来的：``strace -f -z -e trace=open,openat`` 只跑旅程那一条，工作区里打开的目录逐个与指纹的树对，除了
``notifications`` 还差 ``projects/shellwork``，体征写着 ``from shellwork import jobs``。看的时候要把 ``__pycache__`` 里的也算上：有缓存时只打开
``.pyc``，把它滤掉就看不见（第一遍这样漏过 ``shellwork``）。旅程还打开了 ``projects/kiteline``：它是共享环境里自动加载的 pytest 插件，每个项目的
测试都一样，不是旅程要的，没有写进来。

补完以后指纹的树里有这三个目录。下一次再漏怎样当场说出来，仍在 loommux#045 的“条件看得全”里。
