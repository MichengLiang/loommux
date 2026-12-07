# loommux

IPython 的 Agent 前端：人在 IPython 前看得见、摸得着的，经工具调用干活的 Agent 也拿得到。一个守护者按名字拉起与收掉
IPython kernel，Agent 经 MCP、命令行或 Python 句柄交格子、看一眼、接着等；建在 Hypermorph 上。

这是一个已经注册到当前 uv workspace 的 Python 包，有自己的 git 仓库。

0.4.0 及以前（同步的 jupyter_client 桥、八个 MCP 工具，git 标签 `v0.1.0`–`v0.4.0`）是它重构之前的实现；设计文档里称作
loommux 0.4，`docs/explanation/design.rst` 末尾说明它在哪里。

## 导入与运行

```python
import loommux
```

命令行：守护进程是 `loommux serve`；领 kernel、交一格并等、接着等、看一眼也都是命令，只有一个 Bash 的 Agent 照样能用
（`docs/how-to/command-line.rst`）。命令行是一位信使，每次调用一个请求，等待发生在守护者的门里。

守护进程的设置写在配置目录里：从工作目录往上找最近的 `.loommux/`（`config.py` 与开机文件的 `startup/`），`loommux init`
建一个带注释的；这个项目自己有一份，开发时听 8812，每天用的那一台在 workbench 根上、听 8811（`docs/explanation/config.rst`）。

```bash
uv run --package loommux loommux --help
```

## 检查

```bash
uv run --package loommux docparts check projects/loommux
```

一条命令同时跑几条车道：Ruff（代码与格式）、BasedPyright、complexipy；pytest；地图与阅读文档的校验、
文章检查（每篇都拼得进阅读文档，引用与 py 名字都对得上）；文章里的例子；源码包清单。命令由 docparts 提供，
项目里的 `just check` 调的就是它。

## 文档

用 loommux 的人与 Agent 动手之前读一页阅读文档，按用它的方式各有一份：在 IPython 里托管、用 Python 句柄的读 `docs/reading.txt`；
只有一个 Bash、用命令行的读 `docs/reading-cli.txt`；经 MCP 的读 `docs/reading-mcp.txt`。

- `CONTRIBUTING.rst`：给改这个项目的人：先读什么、代码住在哪里、写法、工具链的说明书、用图查交叉信息；
- `docs/explanation/design.rst`：为什么是这个形状，总纲，末尾列出按话题分的各篇；`docs/explanation/architecture.rst`：代码住在哪里；`docs/reference/spec.rst`：每个对象、命令与消息的准确含义；
- `docs/how-to/`：操作指南；
- `docs/map.rst` 是每个文件一行的地图，三份阅读文档由 `docs/reading*.rst` 三份配方拼成，都是投影，不手改。源码或文档变了，
  重新生成：

```bash
uv run --package loommux docparts map projects/loommux
uv run --package loommux docparts reading projects/loommux
```

## IPython 工作台

```python
from pathlib import Path

workbench = Path("/home/t103o/workbench")
project = workbench / "projects/loommux"
src = project / "src"
tests = project / "tests"
```

在这个项目上接着干活，kernel 新开或重启以后 `%run /home/t103o/workbench/projects/loommux/maintenance/workbench.ipy`。
workbench 的共享环境由 uv 管理；依赖变化时在 workspace 根目录执行 `uv sync --all-packages`。
