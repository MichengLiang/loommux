# 050 quire 配置的 read 白名单可以换成 exclude：vendor/ 用 exclude 挡

:发现: 2026-12-18，小汤，审读 quire 嵌着的仓库那一轮（quire a7537da）以后，查这一圈的 .quire/config.toml 时
:代码版本: ``99cfe19``
:性质: 上游变更
:来自: quire
:影响: 根上新添的目录或文件要记得加进 read，不加就悄悄不进 loommux 的图

## 现象与复现

``.quire/config.toml`` 写 ``read = [".loommux", "CONTRIBUTING.rst", "docs", "hatch_build.py", "maintenance", "scripts", "src", "story", "tests"]``，
为的是挡住 ``vendor/``（上游的副本，``docs/explanation/distribution.rst``）；注释自己写着“根上新添的目录或 .py、.rst 文件，在这里加一项”。

2026-12-18 量过：换成 ``exclude = ["vendor/**"]``、去掉 ``read`` 以后，多进图的文件按第一级路径数是：``spikes/`` 11 个（其中有
``spikes/01-sessionless-door/harness.py``、``probe_host.py``、``probe_peer_lookup.py``、``REPORT.md`` 与 ``spikes/README.md``），
``raw/`` 2 个，根上的 ``README.md``、``CHANGELOG.md``、``LICENSE``、``justfile``、``pyproject.toml``、``package.json``、``pnpm-lock.yaml``、
``pnpm-workspace.yaml``、``.gitignore``、``.gitattributes`` 与 ``.github/`` 下 1 个（``git ls-files --cached --others --exclude-standard`` 加
``PurePath.full_match`` 现算）。

## 为什么提

书帖 v0.52 起配置有 ``exclude``：照整条文件路径配，从仓库根写起（书帖《配置写在仓库里》的“不读哪些文件”）。书帖的决定
《生成的文件写成路径模式排除》不取白名单：根上新添的目录与文件不加进名单，就悄悄不进图，没有提示。quire a7537da 起，根以下另放着
``.quire/config.toml`` 的目录（嵌着的仓库）也由 quire 自己认，不必写进 ``read`` 或 ``exclude``。

## 要你们定的

多进来的那些该不该进图，例如 ``spikes/`` 与 ``raw/``；不该进的一并写进 ``exclude``。改与不改都由你们定，这封只是转告。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/050-quire-read-allowlist-to-exclude.rst``）

换成 ``exclude = ["vendor/**", "raw/**"]``，``read`` 去掉。``raw/`` 是小亮留下的原始资料，不入库，不进图（小亮 2026-12-19 同意）；``spikes/`` 与根上的文件照进。
投影两次比过：进图的文件从 572 个到 601 个，多的是 ``spikes/`` 14 个与根上的、``.github/``、``.quire/`` 的，没有 ``vendor/`` 与 ``raw/`` 的。
