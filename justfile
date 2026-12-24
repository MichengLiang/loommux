# loommux 的命令：在项目目录运行，用工作区共享的环境。t、check、docs、fmt 与别的 Python 项目同名同义，touchstone 讲为什么是这个样子。
# 配方上方最后一行注释就是 just 列出来的说明，所以那一行自己要说得完整：什么时候用它。理由写在它上面，或 docs/explanation/testing.rst。

# 参数原样交给配方（"$@"）：带空格的（-k "a or b"）不会散开
set positional-arguments

# tmp_path 放在项目的 tmp/ 下，由 pytest 按编号各开一个、上锁、只留最近三次：几位同时跑，谁也不清掉谁的。不写固定的 --basetemp：后起的一开场就清空它，
# 先起的那一位跟着红（2026-12-25 两位错开三秒跑 just t，头一轮就红了两条）。门禁的那一个由 docparts 写死，它自己排队，不会撞。
export PYTEST_DEBUG_TEMPROOT := justfile_directory() / "tmp"

web_dir := justfile_directory() / "src/loommux/web"
run := "uv run --package loommux"
# 页面的两份都不读的：文章、Python 的测试与旅程、维护材料。
page_unread := "--unread docs --unread tests --unread story --unread maintenance --unread spikes --unread .github --unread CONTRIBUTING.rst --unread CHANGELOG.md"

# 列出可用的命令
default:
    @just --list --unsorted

# 上次失败的先跑；末尾列出最慢的五条，拿来对跑之前估的数。测试文件跟着源码的模块起名（docs/explanation/testing.rst 的“目录：坏了该去改谁”）。
# 先估它要几秒，再跑。改了 observer/page.py 就跑 just t tests/observer/test_page.py；给路径跑那里的全部测试，不给跑单元层
[group('改代码中')]
t *paths: _tmp
    #!/usr/bin/env bash
    set -euo pipefail
    pytest=({{ run }} python -m pytest --ff --durations=5)
    if [ $# -eq 0 ]; then
        # 全跑，不按改动选，也不并行：选与起 worker 都省不下几秒。一秒是单元层的预算（testing.rst 的“预算：变慢了有人知道”）。
        exec "${pytest[@]}" --fail-slow 1 --fail-slow-setup 1 -m "not integration and not e2e" tests
    else
        # 各层都在，起真 kernel 的本来就更久：一条八秒。比正常最慢的宽，又短于白等一次默认闹钟的十秒（同一篇的“预算”）；更久的自己写 fail_slow。
        exec "${pytest[@]}" -n 8 --dist worksteal --fail-slow 8 --fail-slow-setup 8 "$@"
    fi

# 排好格式，连同 import 的次序；不给路径排整个项目
[group('改代码中')]
fmt *paths:
    {{ run }} ruff check --fix "${@:-.}"
    {{ run }} ruff format "${@:-.}"

# 重写的是命令行随包的 help.json、oneshot.json，页面的类型与浏览器测试用的类的描述；测试核对它们与源码一致。
# 改了领域类，或 cell、look、wait、serve 的 docstring 以后：重写照它们生成的那几份文件
[group('改代码中')]
generated:
    {{ run }} python scripts/export_generated.py

# 分车道同时跑代码（ruff、格式、basedpyright、complexipy）、测试（8 个 worker 与覆盖率，参数在 pyproject 的 [tool.docparts] pytest）、地图与文章、
# 文章里的例子、源码包；再核对页面注释指着的那几节还在；最后是页面的两份（docs/explanation/testing.rst 的“页面的测试：给定状态的，与接守护者的”）。
# 页面：pnpm gate，不读 Python；页面接守护者：pnpm e2e:daemon，起真守护进程的那几条，Python 源码也是它的条件。
# 先后跑，不同时：页面的构建写 src/loommux/browser，源码包正读 src。提交时不用跑它，自己挑相关的几条（同一篇的时刻表）。
# 收桌、推送、发布之前：门禁，整个验收一遍。动了什么就重新验什么，没变的沿用上一次的通过；--force 全部重跑
[group('交付前')]
check *args: _web-deps
    {{ run }} docparts check . "$@"
    {{ run }} python scripts/page_comments.py
    {{ run }} docparts once 页面 "$@" --unread '*.py' {{ page_unread }} -- pnpm -C {{ web_dir }} gate
    {{ run }} docparts once 页面接守护者 "$@" {{ page_unread }} -- pnpm -C {{ web_dir }} e2e:daemon

# 与门禁一样不判预算。参数原样交给 pytest，例如 just test -k "reaping or lives"。
# 想看全部测试、不要覆盖率时：8 个 worker，一分半上下
[group('拿不准时')]
test *args: _tmp
    {{ run }} python -m pytest -p no:fail-slow -n 8 --dist worksteal tests "$@"

# 让“机器慢”这个条件常常出现（docs/explanation/testing.rst 的“判据只取决于被测的树”）。慢是有意造的，不判预算。
# 测试时红时绿，或改了并发与收尾的代码时：只给两个核跑全部测试
[group('拿不准时')]
stress *args: _tmp
    taskset -c 0,1 {{ run }} python -m pytest -p no:fail-slow -n 8 --dist worksteal tests "$@"

# 往纯逻辑的那几块里埋错，一次一处；埋哪几块在 pyproject 的 [tool.mutmut]，为什么见 docs/explanation/testing.rst 的“绿的凭什么信”。
# 怀疑测试不管用，或大批搬动测试的前后：埋错，列出没有一条测试认得出的，约两分钟；给名字只埋那几块，例如 just mutate keeper.housekeeping.selection
[group('拿不准时')]
mutate *names:
    #!/usr/bin/env bash
    set -euo pipefail
    # 环境里的 PYTHONPATH 若指着原来的源码，埋下的错就没有人碰得到。
    mutmut() { env -u PYTHONPATH {{ run }} python -m mutmut "$@"; }
    chosen=()
    for name in "$@"; do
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

# 想看整条路走不走得通：起真实的守护者与 kernel 把故事走一遍，每一幕带断言，约半分钟；门禁里也有它
[group('拿不准时')]
story:
    {{ run }} python story/journey.py

# http://127.0.0.1:8812/ 是页面，/inspector 是检查器；读项目自己的 .loommux/。日常那一份听 8811，大家的 kernel 都在上面，不拿它试改动。
# 想亲手用一用改过的代码：构建页面，另起一个守护进程，听 8812
[group('跑起来看')]
serve *args: web
    {{ run }} loommux serve "$@"

# 只构建页面到 src/loommux/browser（不进 Git）；serve 自己会先做这一步
[group('跑起来看')]
web: _web-deps
    cd {{ web_dir }} && pnpm build

# 只想看一眼拼出来的地图 docs/map.rst 与各份阅读文档 docs/reading*.txt：平时不用跑，check 开跑时自己重拼
[group('难得用')]
docs:
    {{ run }} docparts refresh .

# 门禁里的冒烟离线建 wheel、离线装锁里的版本，缓存空了就红（scripts/warm_cache.py 写着为什么）。
# 门禁说 uv 缓存缺东西时：联网补齐
[group('难得用')]
warm-cache:
    {{ run }} python scripts/warm_cache.py

# SDK 的 JavaScript 随 hypermorph 包分发：链接指向已安装包的 javascript/，包装在哪里由 Python 环境说了算。
# pnpm 经 socks 代理会卡住或断开，安装时去掉 ALL_PROXY；项目根的 pnpm-workspace.yaml 让 pnpm 停在这里。
_web-deps:
    ln -sfn "$({{ run }} python -c 'import hypermorph, pathlib; print(pathlib.Path(hypermorph.__file__).parent / "javascript")')" {{ web_dir }}/hypermorph
    env -u ALL_PROXY -u all_proxy pnpm install --frozen-lockfile

# tmp/ 不入库，新检出里没有它；PYTEST_DEBUG_TEMPROOT 指着的目录要先在，pytest 不替它建，用到 tmp_path 的测试都会报错。跑 pytest 的配方都依赖这一条。
_tmp:
    @mkdir -p tmp
