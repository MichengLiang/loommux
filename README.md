# loommux

[![CI](https://github.com/MichengLiang/loommux/actions/workflows/ci.yml/badge.svg)](https://github.com/MichengLiang/loommux/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/loommux.svg)](https://pypi.org/project/loommux/)

IPython 的 Agent 前端：人在 IPython 前看得见、摸得着的，经工具调用干活的 Agent 也拿得到。一个守护者按号拉起与收掉
IPython kernel，Agent 经 MCP、命令行或 Python 句柄交格子、看一眼、接着等；建在 Hypermorph 上。

0.5 是一次不兼容的重写（[CHANGELOG](https://github.com/MichengLiang/loommux/blob/main/CHANGELOG.md)）。0.4.0 及以前（同步的
jupyter_client 桥、八个 MCP 工具，git 标签 `v0.1.0`–`v0.4.0`）是重写之前的实现，设计文档里称作 loommux 0.4，
[design.rst](https://github.com/MichengLiang/loommux/blob/main/docs/explanation/design.rst) 末尾说明它在哪里。

## 安装

```bash
uv tool install loommux    # 命令行与守护进程
pip install loommux        # 或装进你的 IPython 所在的环境：要在 IPython 里托管守护者时
```

要 Python 3.13 以上。Hypermorph、书帖（quire）、圈点与 shellwork 没有发布：wheel 带着它们的副本（顶层的 `hypermorph`、`quire`（只有
reST 方言的读者）、`quandian` 与 `shellwork` 四个包），元数据里只写第三方依赖
（[distribution.rst](https://github.com/MichengLiang/loommux/blob/main/docs/explanation/distribution.rst)）。
PyPI 上另有无关的 `hypermorph` 与 `quire` 两个包，别与 loommux 装进同一个环境：它们写的是同名的顶层包。

## 平台

主场景是 Linux：kernel 的每一生放进 systemd 用户实例的一个 scope（cgroup v2），要 systemd 用户实例在运行；没有的机器（多数容器）在
`.loommux/config.py` 里写 `boundary = "process_tree"`。macOS 有完整的译本（边界是进程组加以 kernel 为根的进程树）。每次推送，CI 在
GitHub 托管的 macOS 26 与 Ubuntu 26.04 机器上把装好的 loommux 真的用一遍。Windows 留了口：接口都在，拉起 kernel
时说还没有 Windows 的译本；眼下 `loommux serve` 在 Windows 上起来就停，卡在上游 Hypermorph 的信号处理。各平台怎样做、不承诺
什么，以及 Windows 卡在哪里，见 [platforms.rst](https://github.com/MichengLiang/loommux/blob/main/docs/explanation/platforms.rst)。

## 起步

```bash
loommux init     # 在这里建 .loommux/：config.py（每一项都注释着）、startup/、.gitignore
loommux serve    # 守护进程：读最近的 .loommux/，没有时听 127.0.0.1:8811
```

说明里起外部命令写的 `shellwork.run(...)` 随 wheel 带着。要每台 kernel 开机就有它，在 `.loommux/startup/` 放一个开机文件，例如
`20-shellwork.ipy`（加了开机文件，重启守护者）：

```python
import shellwork
%load_ext shellwork.ipython
```

地址上：根是 loommux 的页面（看板：每个 kernel 在干什么、占多少，回收没人用的），`/inspector` 是 Hypermorph 的检查器，`/mcp/` 是
MCP 门。用它有三种方式，能力是同一份，交回的醒来那一页逐字相同：

- 宿主只会说 MCP（Claude Code 这类）：连 `http://127.0.0.1:8811/mcp/`，先 `use` 一台，再 `cell`、`look`、`wait`
  （[mcp.rst](https://github.com/MichengLiang/loommux/blob/main/docs/how-to/mcp.rst)）。
- 只有一个 Bash：命令行是一位信使，每次调用一个请求，等待发生在守护者的门里
  （[command-line.rst](https://github.com/MichengLiang/loommux/blob/main/docs/how-to/command-line.rst)）：

  ```bash
  loommux daemon create --description "跑测试" --cwd /path/to/project   # {"value": "1"}：守护者发的号
  loommux wait 1
  loommux cell 1 --source 'print(6 * 7)'
  ```

- 在 IPython 里：守护者交给 Hypermorph 的 Workbench 托管，用 Python 句柄
  （[host.rst](https://github.com/MichengLiang/loommux/blob/main/docs/how-to/host.rst)）。

Agent 动手之前读一页阅读文档，按用它的方式各有一份：
[Python 句柄](https://github.com/MichengLiang/loommux/blob/main/docs/reading.txt)、
[只有 Bash](https://github.com/MichengLiang/loommux/blob/main/docs/reading-cli.txt)、
[经 MCP](https://github.com/MichengLiang/loommux/blob/main/docs/reading-mcp.txt)。

## 文档

- [design.rst](https://github.com/MichengLiang/loommux/blob/main/docs/explanation/design.rst)：为什么是这个形状，总纲，末尾列出按话题分的各篇；
- [architecture.rst](https://github.com/MichengLiang/loommux/blob/main/docs/explanation/architecture.rst)：代码住在哪里；
- [spec.rst](https://github.com/MichengLiang/loommux/blob/main/docs/reference/spec.rst)：每个对象、命令与消息的准确含义；
- [how-to/](https://github.com/MichengLiang/loommux/tree/main/docs/how-to)：操作指南。

## 参与

改它的人先读 [CONTRIBUTING.rst](https://github.com/MichengLiang/loommux/blob/main/CONTRIBUTING.rst)：先读什么、代码住在哪里、写法、
命令与门禁、怎样发布。loommux 在作者的 uv 工作区里开发，整套测试用到只在那里的测试守卫；公开仓库的 CI 在 macOS 上从仓库建分发物，
装进全新的环境，跑译本的测试与托管一生的冒烟。

## 许可证

Apache-2.0，见 [LICENSE](https://github.com/MichengLiang/loommux/blob/main/LICENSE)。发出去的 wheel 带着的副本随它一起发。
