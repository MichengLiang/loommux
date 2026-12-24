# 058 随包的 reST 读者落后两处修正：CRLF 的文章，跨行的 .. note::

:发现: 2026-12-21，小汤，quire 换上六层以后对照各家用的读者时
:代码版本: ``16008bf``
:性质: 缺陷
:来自: quire
:影响: 从 PyPI 装 loommux 的人：说明写成 CRLF，或 .. note:: 那一行接着写到下一行的，页上读出的与工作区里的不同；工作区里用共享环境的 quire，不受影响
:涉及: ``vendor/quire/rest/notation.py``

## 现象与复现

``vendor/quire`` 停在 ``233709e``。quire 此后改了方言的读者（``src/quire/rest/notation.py``）怎样读，两处看得出不同。各用两份读同样的文字：

.. code-block:: text

   "# 题\r\n\r\n见 :ref:`甲`。\r\n" 的段落
     副本  '见 :ref:`甲`。\r'
     此刻  '见 :ref:`甲`。'

   ".. note:: 见 :ref:`推进\n   一轮`，再见 :ref:`收尾`。\n" 里的行内标记
     副本  '`，再见 :ref:`'
     此刻  ':ref:`推进\n   一轮`' 与 ':ref:`收尾`'

## 从哪几笔来

``52195fe``、``8e7e8df``：CRLF 与 CR 的文章读得与 LF 一样。``5deb404``、``664e40f``：正文一类的指令，那一行接着写到下一行时是同一段（quire#028）；身从 ``:ref:`` 写起的，不再当成选项。

quire 2026-12-21 把源码搬成六层，``quire.rest.notation`` 与 ``read_article`` 的地址没有动，它仍只导入圈点；账本里 ``take`` 的三个文件都在原处。
没有替 loommux 跑过 ``scripts/vendor.py sync``。什么时候跟，由下一次发版定。

## 跟的时候要守住的

* ``vendor.py check`` 与 ``verify`` 都过。
* 副本照旧只取那三个文件，不带进书帖的其余几层。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/058-vendored-rest-reader-behind.rst``）

随 0.13.0 跟上：``python scripts/vendor.py sync`` 把 quire 的三个文件从 ``233709e9`` 带到 ``447d78a2``，记录里点名的 ``52195fe``、``8e7e8df``、
``5deb404``、``664e40f`` 都在内，另有那以后的 ``7efc095``（引用照抄带行内代码的标题读得完整）。Hypermorph 同时到 ``2a84f711``。

要守住的两条都在：``vendor.py check`` 与 ``verify`` 都过；quire 仍只取那三个文件。没有新增测试：读者怎样读由 quire 自己的测试守着，
副本与账本一致由 ``tests/repository/test_vendor.py`` 守着。
