# 列出可用的命令
default:
    @just --list

# 走一遍八幕旅程：起真实的网关与内核，每一幕带断言
story:
    uv run python story/journey.py

# 起网关供手动试用：http://127.0.0.1:8811/docs
serve:
    uv run kernel-wait

# 静态检查
check:
    uv run ruff format --check
    uv run ruff check
    uv run basedpyright
