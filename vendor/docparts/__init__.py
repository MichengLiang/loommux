"""从已有材料里取出可装配的部件。

文档由一位读者读（为什么，见 explanation/one-reader）：圈点按 docparts 方言把文章读成圈，其余各样都站在读好的树上。

``docparts.notation``
    docparts 方言：写成圈点的表，一篇文章读成圈的树，交出每一节的范围、深浅与名表条目。
``docparts.addresses``
    标题地址：正文 ``:ref:`` 写标题，重名时用 ``::`` 往上补一级；在一个文件里选节，``:ref:``、``:doc:`` 目标名的补法。
``docparts.references``
    引用在书帖的图上：投影项目所在的仓库，查每处引用连着几条边，答一个目标名的拥有者。
``docparts.assembly``、``docparts.pyapi``
    一份配方 → 一页 reST 原文，即阅读文档：``include-section`` 与 ``literalinclude`` 换成它们指向的原文，``auto*`` 指令换成 griffe 静态读出的 API，
    引用换成它在页上显示的文字。
``docparts.articles``
    每篇文章照阅读文档的拼法拼一遍，引用在项目所在仓库的书帖图上查，py 角色查名字还在不在。
``docparts.doctests``
    文章里的例子：同一位读者认出来，交给标准库 ``doctest`` 跑。
``docparts.index``
    源码里的职责、依赖、承诺与约束 → 一份可读的视图（地图）。
``docparts.issues``
    ``docs/issues`` 里的问题记录 → 问题簿，以及 ``docparts check`` 用的形状检查。写记录的人读
    ``docs/reading-issues.txt``，问题簿的用法、约定与 API 拼成的单独一份阅读文档。
``docparts.gaps``
    ``docs/gaps`` 里的差距报告：设计与代码之差，一次勘察的结果，补完即删；写、加、补、拼读与形状检查。写报告、补差距的人读
    ``docs/reading-gaps.txt``。它与 ``issues`` 共用 ``docparts.snapshot`` 里快照文档的读法。
``docparts`` 命令（``docparts.project``、``docparts.map``、``docparts.build``、``docparts.checks``、``docparts.fingerprint``、``docparts.passes``、``docparts.unread``、``docparts.once``、``docparts.trace``）
    对每个项目：地图、阅读文档、文章检查、例子与完整检查，Python 项目另有代码、测试与源码包车道；条件没变的车道沿用上一次的通过，项目自己的检查用 ``docparts once`` 包住，也一样；``docparts trace`` 看一条命令实际读了什么。配置在 ``pyproject.toml``
    的 ``[tool.docparts]`` 或（不是 Python 的项目）项目根的 ``docparts.toml``。各项目调同一份，不各抄一份脚本。
``docparts.adhoc``
    一段配方 → 拼好的一页 reST，读完就扔：手头的事要读几篇里的几节、几个对象的 API 时。要拼一页来读的人读
    ``docs/reading-assemble.txt``，``assemble`` 的用法与配方的写法拼成的单独一份阅读文档。
``docparts.examples.keyvalue``
    一个刻意做小的键值解析包，docparts 自己的文档拿它当 API 与 ``literalinclude`` 的样例。

``notation`` 在最底下，只用 ``addresses`` 的名表条目；``assembly`` 用它读、拼，引用问 ``references`` 投出的图；``articles``、``doctests``、``snapshot`` 都站在
``notation`` 上，``issues`` 与 ``gaps`` 用 ``snapshot`` 读快照、用项目坐标找到各自的目录。``index`` 与它们平行：只读 Python 源码。

顶层不导出名字：每个模块自己声明对外承诺。
"""

__all__: list[str] = []
