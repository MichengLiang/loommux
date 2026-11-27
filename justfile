# 列出可用的命令
default:
    @just --list

# 旅程：起真实的守护者与 kernel 把故事走一遍，每一幕带断言
story:
    uv run python story/journey.py

# 守护进程：http://127.0.0.1:8811/ 是检查器
serve *args:
    uv run kernel-wait {{args}}

# 门禁：格式、静态检查、类型、测试、文档
check: && docs
    uv run ruff format --check
    uv run ruff check
    uv run basedpyright
    uv run pytest -q

# 文档不构建。docs/ 下的文章照 docparts 的写法写，由 docparts 读：拼得出来、引用与 py 名字对得上。docparts 是
# workbench 的工具，不在本项目的环境里，所以从 workbench 根运行。README 要给 PyPI 看，守标准 reST，由 docutils 校验。
docs:
    cd {{justfile_directory()}}/../.. && uv run --package docparts docparts articles {{justfile_directory()}}
    uv run docutils --halt=warning --report=warning README.rst /dev/null
