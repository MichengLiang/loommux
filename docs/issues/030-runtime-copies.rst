# 030 离开工作台装不上：Hypermorph、docparts、圈点没有发布，运行时要的那部分随 wheel 带走

:发现: 2026-12-10，小汤，与小亮调查跨平台时，为 CI 的 macOS 机器与发布准备
:代码版本: ``be0e831``
:性质: 愿望
:影响: 工作台之外装不上 loommux：照现在的声明会装进 PyPI 上一个无关的同名 hypermorph；CI 的 macOS 机器与以后的发布都卡在这里
:涉及: ``pyproject.toml:17-25、65-66``
:相关: loommux#029 的 CI 要在 macOS 上装这份 wheel

## 现在的样子

``pyproject.toml`` 的运行时依赖写着 ``hypermorph[http,typer,mcp]``，来源是工作区成员（``[tool.uv.sources]`` 的
``hypermorph = { workspace = true }``）。Hypermorph 不公开发布（它的 ``maintenance/build-and-check.rst`` 的“交付到别处”）；它又依赖
docparts，docparts 依赖圈点（quandian），这两个也没有发布（PyPI 上查 ``docparts``、``quandian`` 都是 404）。

PyPI 上另有一个无关的 ``hypermorph``：0.1.2，2020-08-26 上传，“operational API for information management and data transformations-analytics”，
顶层模块也叫 ``hypermorph``（下载它的 wheel 看过）。所以在工作台之外照现在的声明安装 loommux，装进来的是这一个，``import hypermorph``
导入的是别人的包（推断，没有真装）。CI 的 macOS 机器与以后的 PyPI 发布都在工作台之外。

## 运行时要的是哪些（按实际导入算）

声明里的闭包（workbench 根 ``uv.lock``）从 loommux 走到 hypermorph、docparts、quire、quandian 四个工作区成员，外加 docparts 带来的
griffelib、pyoxigraph。按运行时实际导入算要少得多（读码）：

* loommux 的源码只导入 ``hypermorph``；``testguards`` 只在测试里（``tests/conftest.py`` 的 ``pytest_plugins``），是开发工具。
* Hypermorph 切命令与对象的说明时延迟导入 ``docparts.notation``（``playground/Hypermorph/src/hypermorph/objects/docstrings.py:63``）。
  ``notation.py`` 只导入圈点与 ``docparts.addresses``；``addresses.py`` 只用标准库；``docparts/__init__.py`` 不导入任何东西。
  圈点在 ``uv.lock`` 里零依赖。
* docparts 其余部分（门禁、地图、阅读文档、文章检查）、quire、griffelib、pyoxigraph 都是开发工具。
* Hypermorph 在运行时从包目录送出构建产物（``playground/Hypermorph/src/hypermorph/http/application.py:65-70``、``:205-209``）：
  ``/protocol`` 下 ``javascript/state`` 的 esbuild 产物，与检查器页面 ``workbench/inspector/browser``。它们随 Hypermorph 的 wheel 分发，
  源码与 Node 依赖（``examples/`` 396M、``javascript/`` 72M，多为 node_modules）只在构建时用。

Hypermorph 的 ``docs/explanation/design-direction.rst`` 当初考虑过把方言的读者拷进去，或从 docparts 拆一个只依赖圈点的小包，定的是
“发布给别人时再定边界”；loommux 带它出去，就是那个时候。

## 小亮定下的（2026-12-10）

* 不等 Hypermorph 开源，打一份副本随 loommux 带走；只带运行时要的，开发工具不打包。
* 副本进公开的 ``MichengLiang/loommux`` 仓库可以：Hypermorph、docparts 的那两个模块与圈点的代码随之公开，以后发 PyPI 的 wheel 也带着。

## 打包实测（uv 0.13.13，2026-12-10）

每一样都在一个独立的 venv 里装（``uv venv`` 加 ``uv pip install --python <那个 venv>``，不碰共享环境），副本是一个叫 ``fakehm`` 的包。

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - 办法
     - 结果
   * - uv_build 的 ``[tool.uv.build-backend] data = { purelib = "bundle" }``
     - wheel 里有 ``<分发名>.data/purelib/fakehm``，装好在 site-packages 根上；可编辑安装同样把 ``fakehm`` 拷进 site-packages。
       在工作台里，这份副本会排在经 ``.pth`` 加进来的活 Hypermorph 前面，盖住它
   * - hatchling 的 ``[tool.hatch.build.targets.wheel.force-include]``
     - 同样进了可编辑安装
   * - hatchling 的构建钩子，只在真正的 wheel 里加
     - wheel 带着、sdist 带着 ``vendor/`` 与钩子文件（从 sdist 建的 wheel 照样对），可编辑安装里 ``import fakehm`` 是
       ``ModuleNotFoundError``
   * - 工作区成员再写路径来源 ``hm = { path = "vendor/hm-0.1.0-py3-none-any.whl" }``
     - ``uv lock`` 拒绝：“``hm`` is included as a workspace member, but references a path in ``tool.uv.sources``. Workspace members must
       be declared as workspace sources”

构建钩子是 ``hatch_build.py`` 里的几行，``pyproject.toml`` 写 ``[tool.hatch.build.targets.wheel.hooks.custom]``：

.. code-block:: python

   from hatchling.builders.hooks.plugin.interface import BuildHookInterface


   class Bundle(BuildHookInterface):
       def initialize(self, version, build_data):
           if version == "standard":
               build_data["force_include"]["vendor/fakehm"] = "fakehm"

由此：

* 工作台里只能用活的 Hypermorph（工作区成员），副本只能住在发出去的 wheel 里。Hypermorph 推荐的“把交付的 wheel 放进自己的目录、
  用路径来源依赖它”在工作台里用不了；它的交付件（``scripts/delivery/deliver.py``，可复现，页面已构建）元数据还依赖没有交付件的 docparts。
* uv_build 只有配置、没有钩子；配置里能写的那种打法会漏进可编辑安装。要换成 hatchling 的构建钩子。
* 改写导入的 vendoring（pip 用的 pypa/vendoring，把 ``import x`` 改成 ``pip._vendor.x``）不取（推断）：IPython 里托管守护者时，
  宿主的 Runtime 来自活的 ``hypermorph``，副本里同名的类（例如 ``ObjectNotFoundError``）与它对不上，``except`` 接不住宿主抛的异常。
  副本保持原导入名。
* 带着顶层 ``hypermorph`` 的 wheel 与 PyPI 上那个无关的 ``hypermorph`` 装在同一个环境里会互相覆盖；发出去的 wheel 的元数据不能再写
  ``hypermorph``，只写副本要的第三方依赖。

## 修复要守住的

* 工作台里照旧用活的 Hypermorph、docparts 与圈点：可编辑安装不在共享环境里放任何副本。
* 发出去的 wheel 在工作台之外的全新环境里装得上（只从包索引取第三方依赖，不碰 PyPI 上那个无关的 ``hypermorph``），起得来守护进程、
  交得了一格。
* 副本只含运行时要的：hypermorph（连同它运行时送出的构建产物）、docparts 的 ``notation`` 与 ``addresses``、圈点；开发工具不进。
* 副本的来源（各自仓库里的提交）与内容记在账上，离线核对进门禁；副本里不改，缺陷回上游修，修好再同步（与 ``src/loommux/web/vendored.json``
  对前端副本的做法一样）。
* 副本需要的第三方依赖都在 loommux 的声明里，少一个门禁报出来。
