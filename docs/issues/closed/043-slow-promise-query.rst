# 043 贡献指南里的一条图查询要跑 49 秒，例子车道的时间全花在它上

:发现: 2026-12-14，小汤，设计测试体系时量例子车道
:代码版本: ``55a035f``
:性质: 缺陷
:影响: 每次门禁：例子车道 50 秒，只有贡献指南的 7 条例子，别的 36 篇一条都没有
:涉及: ``CONTRIBUTING.rst:225-235``

## 现象与复现

“spec 的每一节都有测试指着它”那条不变量，2026-12-14 逐句量过：投影整张图 2.7 秒，这一条查询 49.2 秒，其余合计不到 0.1 秒。

## 原因

``FILTER NOT EXISTS`` 里先走 ``cm:contains*``、再找谁指着它，27 节各算一遍，每一遍都翻过全部引用。读查询推断的，没有看引擎的执行计划。

## 换一种写法

先找出被测试指着的那些节，再减掉包含它们的：

.. code-block:: text

   SELECT ?promise WHERE {
     ?section a rst:Section ; cm:file "docs/reference/spec.rst" ; rdfs:label ?promise .
     MINUS {
       { SELECT DISTINCT ?covered WHERE {
           ?occurrence rdf:reifies <<( ?test ?relation ?covered )>> ; cm:file ?file .
           ?covered cm:file "docs/reference/spec.rst" .
           FILTER(STRSTARTS(?file, "tests/")) } }
       ?section cm:contains* ?covered .
     }
   } ORDER BY ?promise

0.95 秒。两种写法对过两次：现在都交回空的；假装没有 ``test_relay.py`` 与 ``test_selection.py``，都交回“动静”与“筛选”。

## 修复要守住的

* 换写法以后，缺口照样报得出来：改的时候再拿掉一个文件试一次。
* 别的项目抄了这一条的，也告诉一声。没有去找过。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/043-slow-promise-query.rst``）

贡献指南的那一条换成记录里的 ``MINUS`` 写法，旁边写明为什么不逐节去问。查询从 49.2 秒到 1.2 秒。

缺口照样报得出来：在一份有自己 git 仓库的副本里拿掉 ``tests/test_selection.py`` 与 ``tests/test_relay.py``，交回“动静”与“筛选”。副本放在
被忽略的 ``tmp/`` 下、没有自己的仓库时，投影出来是空图，什么都不缺，那不算试过。

别的项目没有抄这一条：搜过 ``projects``、``playground``、``playground2`` 与 ``.aktant`` 的 ``*.rst`` 与 ``*.md``，只有 lectern 的
``store.rst`` 提到同一种写法慢，讲的是换引擎的理由。没有寄信。
