# 列出可用的命令
default:
    @just --list

python := justfile_directory() / "../../.venv/bin/python"
web_dir := justfile_directory() / "src/loommux/web"
# 页面的两份都不读的：文章、Python 的测试与旅程、维护材料。
page_unread := "--unread docs --unread tests --unread story --unread maintenance --unread spikes --unread .github --unread CONTRIBUTING.rst --unread CHANGELOG.md"

# 上次失败的先跑；不量覆盖率（docs/explanation/testing.rst 的时刻表）。
# 改代码中：不给路径跑单元层，串行，几秒；给路径跑这些路径里的全部测试，8 个 worker（docs/explanation/testing.rst 的“三层”）。先估要
# 几秒，再跑：末尾列出最慢的五条，拿来对估的数；不给路径一条超过一秒就红，给路径是八秒（同一篇的“预算：变慢了有人知道”）。
t *paths: _tmp
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -z "{{ paths }}" ]; then
        # 单元层一共几秒，起 worker 的时间比测试本身还长，所以串行。
        exec {{ python }} -m pytest --basetemp=tmp/pytest-t -m "not integration and not e2e" --ff --durations=5 --fail-slow 1 --fail-slow-setup 1 tests
    else
        # 各层都在，起真 kernel 的本来就更久：一条八秒。比正常最慢的宽，又短于白等一次默认闹钟的十秒（同一篇的“预算”）；更久的自己写 fail_slow。
        exec {{ python }} -m pytest --basetemp=tmp/pytest-t -n 8 --dist worksteal --ff --durations=5 --fail-slow 8 --fail-slow-setup 8 {{ paths }}
    fi

# 想看全部测试、不要覆盖率时；与门禁一样不判预算。参数原样交给 pytest，例如 just test -k reaping。
test *args: _tmp
    {{ python }} -m pytest --basetemp=tmp/pytest-test -p no:fail-slow -n 8 --dist worksteal tests {{ args }}

# 偶发时、改了并发与收尾的代码时：只给两个核跑全量，让“机器慢”这个条件常常出现（docs/explanation/testing.rst 的“判据只取决于被测的树”）。
# 慢是有意造的，不判预算。
stress *args: _tmp
    taskset -c 0,1 {{ python }} -m pytest --basetemp=tmp/pytest-stress -p no:fail-slow -n 8 --dist worksteal tests {{ args }}

# 怀疑测试不管用时、大批搬动测试的前后：往纯逻辑的那几块里埋错，一次一处，列出没有一条测试认得出的（docs/explanation/testing.rst 的
# “绿的凭什么信”；埋哪几块在 pyproject 的 [tool.mutmut]）。全部约两分钟；给名字时只埋那几块，例如 just mutate contract keeper.selection。
mutate *names:
    #!/usr/bin/env bash
    set -euo pipefail
    # 环境里的 PYTHONPATH 若指着原来的源码，埋下的错就没有人碰得到。
    mutmut() { env -u PYTHONPATH {{ python }} -m mutmut "$@"; }
    chosen=()
    for name in {{ names }}; do
        # 写错一个名字、点了不埋的一块，mutmut 只埋别的，结尾照样报“0 处”
        at="src/loommux/${name//.//}"
        [ -d "$at" ] || [ -f "$at.py" ] || { echo "src/loommux 里没有 $name" >&2; exit 2; }
        grep -qF -e "\"$at/*\"" -e "\"$at.py\"" -e "\"${at%/*}/*\"" pyproject.toml || { echo "$name 不在 [tool.mutmut] 的 only_mutate 里" >&2; exit 2; }
        chosen+=("loommux.$name.*")
    done
    # 每次从头来：mutmut 会沿用上一次埋下的错与结论，改了它的配置也不重来。
    rm -rf tmp/mutants
    mutmut run "${chosen[@]}"
    mapfile -t unnoticed < <(mutmut results | sed -nE 's/^ *(.*): (survived|no tests)$/\1/p')
    echo
    echo "没有一条测试认得出的：${#unnoticed[@]} 处。逐个看：少守了一条约定，就补测试；这样改本来就没有区别，或者只是措辞，就不管它。"
    for name in "${unnoticed[@]}"; do
        echo
        echo "$name"
        mutmut show "$name" | grep -E '^[-+]([^-+]|$)'  # 只要改动的行，不要 --- 与 +++ 两行文件头
    done

# 旅程：起真实的守护者与 kernel 把故事走一遍，每一幕带断言
story:
    uv run python story/journey.py

# 开发用的守护进程，读项目自己的 .loommux/：http://127.0.0.1:8812/ 是 loommux 的页面，/inspector 是检查器（先构建页面）
serve *args: web
    uv run loommux serve {{args}}

# 构建页面到 src/loommux/browser（不进 Git）
web: _web-deps
    cd {{web_dir}} && pnpm build

# 门禁，交付前跑（收桌、推送、发布）；提交时自己挑相关的几条（docs/explanation/testing.rst 的时刻表）。动了什么就重新验什么，没变的沿用
# 上一次的通过，写明是几时的；--force 全部重跑。
# 先是 docparts check，分车道同时跑代码（ruff、格式、basedpyright、complexipy）、测试（8 个 worker 与覆盖率，参数在 pyproject 的
# [tool.docparts] pytest）、地图与文章、文章里的例子、源码包；再核对页面注释指着的那几节还在；最后是页面的两份（docs/explanation/testing.rst 的
# “页面的测试：给定状态的，与接守护者的”）。页面：pnpm gate，类型、lint、格式、查重、无用代码、副本的离线核对、逻辑的测试与对着世界的浏览器测试，
# 不读 Python；页面接守护者：pnpm e2e:daemon，起真守护进程的那几条，Python 源码也是它的条件。
# 先后跑，不同时：页面的构建写 src/loommux/browser，源码包正读 src。
check *args: _web-deps
    uv run --package loommux docparts check . {{ args }}
    {{ python }} scripts/page_comments.py
    uv run --package loommux docparts once 页面 {{ args }} --unread '*.py' --unread src/loommux/web/e2e-daemon {{ page_unread }} -- pnpm -C {{ web_dir }} gate
    uv run --package loommux docparts once 页面接守护者 {{ args }} {{ page_unread }} -- pnpm -C {{ web_dir }} e2e:daemon

# 改了领域类或 cell、look、wait、serve 的 docstring 以后重写生成物：命令行随包的两份，页面的类型与浏览器测试用的类的描述（测试核对它们与源码一致）
generated:
    uv run python scripts/export_generated.py

# 改了源码以后重算地图 docs/map.rst（check 会核对它与源码一致）
map:
    cd {{justfile_directory()}}/../.. && uv run --package loommux docparts map {{justfile_directory()}}

# 改了操作指南或 docstring 以后重写阅读文档 docs/reading.txt（check 会核对它与文档源一致）
reading:
    cd {{justfile_directory()}}/../.. && uv run --package loommux docparts reading {{justfile_directory()}}

# 门禁里的冒烟离线建 wheel、离线装锁里的版本；uv 缓存缺了它们时补齐（要联网，不进门禁；scripts/warm_cache.py 写着为什么）
warm-cache:
    {{ python }} scripts/warm_cache.py

# SDK 的 JavaScript 随 hypermorph 包分发：链接指向已安装包的 javascript/，包装在哪里由 Python 环境说了算。
# pnpm 经 socks 代理会卡住或断开，安装时去掉 ALL_PROXY；项目根的 pnpm-workspace.yaml 让 pnpm 停在这里。
_web-deps:
    ln -sfn "$({{python}} -c 'import hypermorph, pathlib; print(pathlib.Path(hypermorph.__file__).parent / "javascript")')" {{web_dir}}/hypermorph
    env -u ALL_PROXY -u all_proxy pnpm install --frozen-lockfile

# tmp/ 不入库，pytest 只建 --basetemp 的最后一级：新检出里没有它，用到 tmp_path 的测试都会报错。用 --basetemp=tmp/… 的配方都依赖这一条。
_tmp:
    @mkdir -p tmp
