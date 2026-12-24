# 032 给 _cgroup_of 打补丁的测试能让守卫放过跑测试的 scope，cgroup.kill 收掉宿主

:发现: 2026-12-11，小汤，审读号与描述第 2 项（分身的事故报告）时
:代码版本: ``4419c56``
:性质: 缺陷
:影响: 在 loommux kernel 里跑测试的人：这条测试一旦以“守护者在 kernel 启动途中收尾”的方式失败，就收掉跑测试的那台 kernel
:涉及: ``tests/test_reaping.py:149-180``、``src/loommux/platforms/linux/keeper.py:62-87``

## 现象与复现

``tests/test_reaping.py`` 的 ``test_a_life_read_outside_its_own_scope_fails_and_is_never_killed_by_cgroup`` 把
``platforms/linux/keeper.py`` 的 ``_cgroup_of`` 整个换掉：对 ``os.getpid()``（守护者自己）交回 ``tmp_path`` 下的假目录，对 kernel
的第一次读交回另一个假目录，之后照真的读。

2026-12-11 改号（提交 ``5d5b42e`` 之前的中间状态）时，这条测试按旧名字取句柄失败，守护者在 kernel 还在启动时收尾。跑测试的
pytest 进程在一台 loommux kernel 里，也就在一个 ``.scope`` 里。收尾时 ``_settled`` 隔 2 毫秒问一次 ``settled → boundary_of``，
systemd-run 还没把自己搬进新 scope 时，kernel 进程读到的是 pytest 所在的那个 scope：名字以 ``.scope`` 结尾，又不等于被换成假目录的
“守护者自己的 cgroup”，守卫放过，``cgroup.kill`` 写进了宿主的 scope，跑测试的 kernel 被收掉（那位分身随后只好重启 kernel）。
测试改用交回的号以后不再走这条路；之后的全量测试与门禁都套 ``systemd-run --user --scope`` 跑。

2026-12-11 审读时在一台 loommux kernel 里确定地复现了守卫失守，只读 cgroup，不写 ``cgroup.kill``：由这台 kernel 直接派生一个
``sleep``（它与 kernel 在同一个 scope 里，正对应还没搬进新 scope 的 kernel 进程），``boundary_of(<sleep 的进程号>)`` 照常拒绝，
说它没有进自己的 scope；把 ``_cgroup_of`` 换成“对 ``os.getpid()`` 交回假目录、对别的进程照真的读”（那条测试对守护者自己的
换法）以后再调，它交回 ``Scope``，目录正是这台 kernel 自己的 scope。拿这个结果写 ``cgroup.kill``，收掉的就是宿主。

## 原因

``boundary_of`` 的守卫（``src/loommux/platforms/linux/keeper.py:71-73``）判“不是守护者自己的 cgroup”时，自己的那一份也经
``_cgroup_of`` 现读。测试为了让守卫失守时写进假目录，把这一份也换成了假的；于是只要测试本身失败的方式让守护者在启动途中收尾，
真实的读数就和一个假的“自己”比，守卫失去作用。测试本来防的是“守卫失守时别碰真的 cgroup”，补丁的范围却让失守在真读数上也可能
发生。

## 修复要守住的

* 不论测试怎样失败，守卫的“自己”总是真的：测试只替换 kernel 那一侧的读数，或者用别的办法造出“读到守护者自己的 cgroup”，
  不让真实的 kernel 读数去和假的“自己”比。
* 测试进程跑在一台 loommux kernel 里（scope 里）时，全量测试与门禁照样安全，不必另套一层 scope。
* 守卫失守时 ``cgroup.kill`` 写不进真的 cgroup，这条测试原来的意图保留。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/032-patched-cgroup-guard-kills-host.rst``）

测试守住两条（设计在 ``docs/explanation/testing.rst`` 的“会收进程的代码怎样测”）：起真 kernel 的那一条只换 kernel 一侧的第一次读数，守卫的“自己”总是真的；
“读到的正是守护者自己的 cgroup”改由不起进程的单元测试直接问 ``boundary_of``。产品代码没有改。

``tests/test_reaping.py``：``test_a_life_read_outside_its_own_scope_fails_and_is_never_killed_by_cgroup`` 去掉换掉“自己”的那一种；新增
``test_the_boundary_is_a_scope_other_than_the_daemons_own``（三种读数）与
``test_misreading_the_kernel_never_lets_the_guard_hand_over_the_tests_own_scope``（换过读数以后，对一个与测试进程同 scope 的子进程问守卫，只读）。
贡献指南里“外面套一层 scope”那一段随之删去。
