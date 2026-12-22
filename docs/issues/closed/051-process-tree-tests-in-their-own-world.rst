# 051 进程树与守夜人的测试进不了测试自己的进程世界

:发现: 2026-12-18，小汤，2026-12-18 事故以后把测试放进 PID 命名空间时
:代码版本: ``49293ce``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 愿望
:影响: 进程树与守夜人的测试失守时，信号可能落到测试以外的进程上；眼下只有写法与出口的拒收守着

## 现象与复现

shellwork 的整套测试在用户命名空间加 PID 命名空间里跑（shellwork 的 D-035）：测试发出的信号、对 ``ns_last_pid`` 的改动都出不了那个世界，
2026-12-18 那种 ``killpg(1)`` 成了 ``kill(-1)``、收掉使用者全部进程的事故，在里面只是一条红掉的测试。loommux 的测试还都跑在真世界里。
其中会按进程号发信号的是进程树那一组（``tests/platforms/test_process_tree.py``、``test_process_tree_life.py``）：守护者一侧的边界、两份守夜人，
测试里有“号已在别人手里”的情形。

2026-12-18 在 WSL 上照 shellwork 的做法把 loommux 整套放进去（``unshare --user --map-root-user --pid --kill-child --mount-proc``，1 号进程是
收孤儿的小 init）：起真守护者的测试全挂，``systemd-run --user --scope true`` 在里面报 ``Failed to connect to bus: No data available``。

## 原因

实测：用户命名空间里的进程连不上使用者 systemd 用户实例的 D-Bus，``systemd_scope`` 开不起来；loommux 大半测试（起真守护者、真 kernel 的）要它。

推断（没试）：只开 PID 命名空间、用 ``sudo`` 进去再降回原用户，能连上总线，可 ``systemd-run --scope`` 报给 systemd 的是命名空间里的进程号，
systemd 会拿它去认外面同号的进程，把不相干的进程挪进 scope、收这一生时一起收掉，比不进沙箱更危险。

门禁的 pytest 是 docparts 的一条车道（``pyproject.toml`` 的 ``[tool.docparts] pytest``：并行、覆盖率与门槛），只把进程树那一组放进沙箱，
这条车道要分成两段跑、覆盖率要合起来。

## 修复要守住的

* 进程树那一组（不要 systemd 的）在测试自己的进程世界里跑；要真实 systemd 用户实例的照旧在外面，只碰自己贴了标签的 scope。
* 门禁仍是一个入口，两段的覆盖率合起来对同一个门槛；放不进沙箱的机器在入口报出原话，不退回真世界。
* 命名空间里的进程号只在里面唯一：scope 的标签带着守护者的进程号，要标签的测试不能进命名空间，否则两个沙箱里各有一个“守护者 37”。
* 在那之前，进程号那一侧靠 ``docs/explanation/testing.rst`` 的“会收进程的代码怎样测”与出口拒收 0、1 守着。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/051-process-tree-tests-in-their-own-world.rst``）

进程树那一组在自己的用户命名空间加 PID 命名空间里跑：文件开头写 ``pytestmark = pytest.mark.own_world``，参数里写 ``process_tree`` 的那一种情形只标那一个
参数。机制是 testguards 的第四道守卫 ``testguards.world``：外面的 pytest 照常收集、筛选，轮到它时在里面起一个 pytest 只跑这一条，过不过照里面的退出码。

与“原因”一节设想的不同：门禁没有分成两段，覆盖率也不用合。分段的话，平时单跑那个文件的人要记住另一条命令，忘了就又在真世界里；让测试自己进去，``just t``、
``-k`` 与门禁一条命令都不用变。coverage 本来就量子进程，同一批测试在里外量到的行数逐个文件相同。

“要守住的”逐条：

* 要真实 systemd 用户实例的照旧在外面，只碰自己贴了标签的 scope；标签带着守护者的进程号，要它的测试没有进去。
* 门禁仍是一个入口，同一个门槛。
* 开不了命名空间的机器上，这些测试失败，带着 ``unshare`` 的原话，不退回真世界。

新增测试在 testguards 的 ``tests/test_world.py``：里面发 ``kill(-1)``，外面的旁观者还在；留下进程、挂住、开不了命名空间都有。loommux 这边在副本里拆掉
``ProcessTree`` 与守夜人的拒收，两条测试各自变红，外面没有动静。
