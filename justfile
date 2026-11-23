# 列出可用的命令
default:
    @just --list

# 旅程：起真实的守护者与 kernel 把故事走一遍，每一幕带断言
story:
    uv run python story/journey.py

# 守护进程：http://127.0.0.1:8811/ 是检查器
serve *args:
    uv run kernel-wait {{args}}

# 门禁：格式、静态检查、类型、测试、reST 语法
check: && docs
    uv run ruff format --check
    uv run ruff check
    uv run basedpyright
    uv run pytest -q

# reST 只校验语法，不构建
docs:
    #!/usr/bin/env bash
    set -euo pipefail
    for file in README.rst docs/*.rst; do
        uv run docutils --halt=warning --report=warning "$file" /dev/null
    done
