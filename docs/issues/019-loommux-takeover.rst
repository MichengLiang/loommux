# 019 切换的后半：改名为 loommux，老 loommux 退场，工作区里的用户迁过来

:发现: 2026-12-03，小汤，切换 workbench 的守护者时
:代码版本: ``b59257b``
:性质: 愿望
:影响: 老 loommux 不再每天起；工作区里照它的名字与控制模型说话的工具、提示词与记忆在改名与迁移之前对不上

## 现在在哪里

2026-12-03 起，workbench 每天的 IPython 守护者是 kernel-wait：根上的 ``just loommux`` 起 ``kernel-wait serve``，听 8811，配置在
workbench 的 ``.loommux/config.py``（workbench ``971f0e8a``；配置目录的设计见 :doc:`/explanation/config`）。Claude Code 的 ``.mcp.json`` 与
DSH 的 ``patches/mcp.yml`` 都连 ``http://127.0.0.1:8811/mcp/``。老 loommux（``projects/loommux``，8801）不再由 ``just`` 起，但它的包还在
共享的 ``.venv`` 里，工作区里还有一批东西照它的名字与控制模型说话。这一份记的是切换的后半。

## 还连着老 loommux 的地方（2026-12-02 扫的，去掉原始聊天记录与别的项目的测试数据）

* 接线：``.aktant/config.py`` 的 ``loommux_server_url = "http://127.0.0.1:8801/mcp"``；``.claude/settings.json5`` 里讲 ``run_cell``、
  ``timeout_seconds`` 的那段注释。
* kernel 里的环境：``.aktant/vitals_ipython/api.py`` 第 178 行 ``from loommux.daemon import Daemon``（只在命名空间里有老 loommux 的客户端
  时走到；kernel-wait 的 kernel 走 ``KernelWaitHome``，2026-12-03 实测体征照常加载）；``.aktant/notifications/upstream.py`` 用
  ``loommux.notify``。
* 教 Agent 怎么用的文字：hora 的阅读文档（``%%loommux --attach``、``loommux.kernels()``、分身的 ``--kernel 分身-X`` 与
  ``loommux.recycle``）、``.aktant/hora/src/hora_buddies/prompts.py``（“第一次 ``--attach --create``”）、``.claude/default-prompt/*/03-tools.md``、
  workbench 的《关于Ipython工具的思考与践行》的“loommux控制系统”一节、``CLAUDE.md`` 里的 apply-patch 小技巧（``%%apply_patch`` 照旧可用）。
* 作为客户端连它的程序：``.aktant/loommux_ipython.py``（调 MCP 的 ``run_cell``、``freeform``）、``.aktant/runtime.py``（``loommux.client``）、
  ``projects/aktant`` 与 ``projects/ipyagent`` 的运行时（工具名 ``IPython_run_cell``）。
* 只做展示的：DSH 的 ``tool-shaping``、transcripts 的 ``tool-specs.ts``、Claude Code 的 ``ipython-cell-view``；新的工具它们已经认得，
  或不认也不坏。
* 记忆：``project_loommux_connection_lease``、``project_loommux_async_hypermorph``；``feedback_builtin_agent_shares_kernel`` 写着“重建完成以后
  删掉”，hora 那条写着“kernel 能各自等待以后换阅读配方”，两件事的条件都已成立。

## 顺序与为什么

1. 改名：kernel-wait → loommux（包名、命令行、``KERNEL_WAIT_URL``/``KERNEL_WAIT_NAME``、文档）；MCP 服务器名照旧叫 ``IPython``，格子头已经是
   ``%%loommux``，配置目录已经是 ``.loommux/``。名字 ``loommux`` 此刻被老项目的包占着，所以老 loommux 先退出 uv 工作区（退场与改名是一件事的两面）。
2. 迁移上面的用户，每个项目各自提交。排在改名之后：一批用户说的本来就是 ``loommux.*``（``loommux.notify``、``loommux.daemon``），改名以后
   只换写法、不换名字；先迁到 ``kernel_wait.*`` 再改回，就是搬两次家。
3. 验收：一个隔离的 Claude Code 会话加 hora 走一遍：开桌、派伙伴、看体征。

## 修复要守住的

* 改名以后，workbench 的 ``.loommux/config.py``、``just loommux``、``.mcp.json``、DSH 不用再动：端口、路径、服务器名、格子头与配置目录的名字
  今天都已是最终的。
* 配置文件里的日志在 ``.loommux/logs/daemon.jsonl``，文件名不带产品名，改名不动它。
* 老 loommux 退出工作区以后，``uv sync --all-packages`` 不再装它；还在 import ``loommux`` 的用户会在改名完成前坏掉，所以 1 与 2 在同一天做完。

## 等小亮定的

* ``projects/loommux`` 退出 uv 工作区以后，目录留作档案（像 ``projects/aktant-archive``），还是删掉（历史在 git 里）。
* ``projects/aktant`` 与 ``projects/ipyagent`` 两个 GPT 运行时还用不用：用就一起迁到新的工具表；不用，只在它们的文档里标一句连的是已经退场的 loommux。
  hora 的阅读文档里“交给 aktant 会话”还是三种读法之一。
* 改名放在明天这一轮做（建议做：挪到后面，第 2 步要做两遍）。
