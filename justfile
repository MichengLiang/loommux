# 列出可用的命令
default:
    @just --list

# 旅程：起真实的守护者与 kernel 把故事走一遍，每一幕带断言
story:
    uv run python story/journey.py

# 守护进程：http://127.0.0.1:8811/ 是检查器
serve *args:
    uv run kernel-wait {{args}}

# 门禁：docparts check 分车道同时跑代码（ruff、格式、basedpyright、complexipy）、测试、地图与文章、文章里的例子、
# 源码包，并核对地图与阅读文档仍与源一致；输入没变时只报一行、不重跑。它从 workbench 根运行，用的是工作区共享的环境。
check:
    cd {{justfile_directory()}}/../.. && uv run --package kernel-wait docparts check {{justfile_directory()}}

# 改了源码以后重算地图 docs/map.rst（check 会核对它与源码一致）
map:
    cd {{justfile_directory()}}/../.. && uv run --package kernel-wait docparts map {{justfile_directory()}}

# 改了操作指南或 docstring 以后重写阅读文档 docs/reading.txt（check 会核对它与文档源一致）
reading:
    cd {{justfile_directory()}}/../.. && uv run --package kernel-wait docparts reading {{justfile_directory()}}
