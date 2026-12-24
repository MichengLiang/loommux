# 057 注释里的引用没有人查：贡献指南说查，图的配置没有启用读注释的约定

:发现: 2026-12-20，小汤，去掉 :doc: 时扫到 src 与 tests 的注释
:代码版本: ``5acfa62``
:性质: 缺陷
:来自: docparts
:影响: 注释里写的 :ref: 烂了，门禁不报；贡献指南却说 docstring 与注释里的都查
:涉及: ``.quire/config.toml``

## 现象

``CONTRIBUTING.rst`` 写着“docstring 与注释里的也是，都在 quire 的图上查”。``.quire/config.toml`` 的 ``reread`` 只有 ``docstring 里的 reST`` 与
``字符串里的标注``，没有 ``注释里的 reST``：注释里的引用不进图，也就没有人查。这一次换写法，注释里的 6 处 ``:doc:`` 是靠全文搜索找到的。

## 验过的改法

``reread`` 里加上 ``"注释里的 reST"``。2026-12-20 在 ``5acfa62`` 之前的工作树上试过再撤回：``docparts articles .`` 通过，1086 处引用各连着一条边，
没有一处要先修。没有测它让投影慢多少。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/057-comment-references-unread.rst``）

``.quire/config.toml`` 的 ``reread`` 加上 ``注释里的 reST``，照“验过的改法”。2026-12-22 在 0.13.0 以后的树上：``docparts articles .`` 通过，受检的引用从 997 处到 1090 处，没有一处要先修；从头投影一次从 3.8 秒到 4.2 秒。没有新增测试：它自己就是门禁里的一步。
