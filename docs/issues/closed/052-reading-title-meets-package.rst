# 052 阅读文档的根标题与包同名：import 与 automodule 连到它

:发现: 2026-12-18，小汤，docparts 785457b 把地图的页标题改成“<项目名> 的地图”之后，替各项目重新生成地图时
:代码版本: ``e6930e2``
:性质: 缺陷
:来自: docparts
:影响: import loommux 与 automodule:: loommux 在书帖的图上连到阅读文档的根标题，成了多解或错连
:涉及: ``docs/reading.rst``

## 现象与复现

``docs/reading.rst`` 的根标题是《loommux》，与包目录 ``src/loommux`` 同名。标题是书帖图上的一个地址，``import loommux``、``from loommux import …`` 与
``.. automodule:: loommux`` 都连到这一节，成了多解，或者只连到这一节、连错了。quire#022 是同一个形状：quire 上的 ``.. automodule:: quire``
连到包目录与地图、阅读文档的两节《quire》，一共 3 个容器。

## 为什么提

《容器模型》v0.30 的《撞了名，新来的让路》：新写的名字没有说清它讲的是什么，撞上了已有的名字时，新来的让路。阅读文档与地图都比包后来，
单写项目名也没说清它们是哪一份文档。docparts 785457b 已把地图的页标题改成“loommux 的地图”，并在你们的仓库里重新生成了 ``docs/map.rst``
（提交 ``e6930e2``，只动这一个生成文件；不重新生成，``map --check`` 会报地图与源码不一致）。

## 要你们定的

阅读文档的根标题是手写的，改不改、改成什么由你们定，例如“loommux 的阅读文档”。改了以后 ``docparts reading`` 重拼 ``docs/reading.txt``。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/052-reading-title-meets-package.rst``）

根标题改成《loommux 的阅读文档》。改之前，图上有 52 处出现连到这一节（``import loommux`` 与 ``automodule``，它们同时也连着包），改之后一处也没有，只连到包。
另两份的标题（“loommux：经 MCP”“loommux：只有一个 Bash”）本来就不与包同名，没有动。
