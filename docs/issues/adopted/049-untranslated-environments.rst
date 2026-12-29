# 049 还没有译本的环境：Docker 与 K8s 的默认容器、PID 命名空间、subreaper、CI 的 Linux 车道

:发现: 2026-12-17，小汤，与小亮把边界模型做成平台的第二个方向时，读豆包在云沙箱里部署的记录
:代码版本: ``ef52124``
:性质: 新功能
:影响: 在 Docker、Kubernetes 的默认容器、系统容器或 GitHub 的 ubuntu 机器上部署 loommux 的人，不知道该选哪一种边界、选了守得住什么；遇到了要从头再查一遍

## 现在的样子

边界模型成为平台的第二个方向以后（``docs/explanation/platforms.rst``），Linux 上有两种边界：systemd 的 scope（原文）与进程组加
进程树（``process_tree``）。部署的人在 ``.loommux/config.py`` 里写 ``boundary``，``serve`` 在绑端口之前核对所选那一种的前提。
这一次只适配了豆包 2026-12 部署过的那一种机器：Linux，1 号进程是 ``dumb-init``，没有 systemd 用户实例的总线，cgroup 只读，
解释器换成带 ``os.pidfd_open`` 的那一版以后，选 ``process_tree`` 就起得来（原始记录在 ``raw/关于受限容器的loommux.txt``，不入库）。

下面几种环境还没有人走过，各自要做的事不同，遇到哪一种从这里接着做。

## 还没走过的几种

### Docker 与 Kubernetes 默认的应用容器

推断，没有实测：默认把 ``/sys/fs/cgroup`` 只读挂进容器，没有 systemd；默认的 seccomp 配置不让非特权进程建 user namespace。
照豆包那台的推断，``process_tree`` 应当能用。要验：在 ``docker run`` 默认参数起的容器里 ``serve``、交一格、回收、``kill -9`` 守护者，
看进程树与守夜人；精简镜像里没有 ``ps``（Debian slim 不带 procps），Linux 的守夜人读 ``/proc``，不受影响（推断）。
1 号进程是 loommux 自己时（没有 ``tini``、``dumb-init``），过继给它的孤儿没有人收尸，会积成僵尸：要验是不是这样，以及要不要在文档里
写“容器里用 ``--init``”。

### 系统容器（LXD、Incus、带 systemd 的 podman）

推断：里面跑着 systemd，``loginctl enable-linger`` 以后用户实例在，原文的 scope 直接能用。要验一次，写进部署的说明。

### PID 命名空间（bwrap、``unshare --pid``）

推断：命名空间的 1 号进程一退出，内核收掉里面的全部进程，是与 cgroup 一样完整的边界，而且不要 cgroup 的写权限；可它要非特权
user namespace，默认的 Docker 与 Ubuntu 24.04 的 AppArmor 都可能拦。值不值得成为第三种边界，看有没有哪台机器“没有 systemd 用户实例、
却允许 user namespace”。要验：这样的机器上 kernel 的进程号、中断只打前台、工作目录（``/proc/<pid>/cwd``）在命名空间里怎样对上。

### 进程树收紧一档：subreaper

实测（2026-12-17，WSL）：根进程先 ``prctl(PR_SET_CHILD_SUBREAPER)`` 再两次 ``execve``，属性保留，双重 fork 出去的孤儿过继给它，
进程树认得出。kernel 设成 subreaper，进程树在 kernel 活着时就是全的；补不上的仍是 kernel 自己先死。代价：过继来的孤儿退出以后成了
kernel 名下的僵尸，ipykernel 不收，一直留到这一生结束（推断）。这次没做，因为没验过有没有人被这个洞绊到。要验：有人报“回收以后还剩进程”，
先看是不是双重 fork 的那一种。

### CI 的 Linux 车道

``CONTRIBUTING.rst`` 的“发布”写着 CI 上没有 Linux：GitHub 的 ubuntu 机器不一定有 systemd 用户实例。现在可以在那里写
``boundary = "process_tree"`` 跑一条 Linux 车道（推断）。要验：托管机器上 ``process_tree`` 的测试与装 wheel 的冒烟。

2026-12-22 做了：``ci.yml`` 的 ``linux``。上面那句顾虑不成立，Ubuntu 26.04 与 24.04 的托管机器都有 systemd 用户实例，所以两种边界都跑，跑的是装好那一份的
验收（``scripts/accept.py``）；进程树自己的测试离不开 testguards，又要非特权用户命名空间，那里开不了，仍只在工作台的门禁里。其余几种还没有人走过，这份记录
为它们开着。

## 做的时候要守住的

* 用哪一种边界是部署的人说的，loommux 不探测、不悄悄换；所选那一种的前提在 ``serve`` 绑端口之前核对，不成立就不启动，说出原话与
  别的选择。
* 一种差异归哪个方向，照 ``src/loommux/platforms/CONTRIBUTING.rst`` 判；升级就能消失的（例如解释器缺 ``os.pidfd_open``）定成下限，不开译本。
* 每种边界守不住的，写在 ``docs/explanation/platforms.rst`` 它那一节的“不承诺的”里，也写进 ``init`` 示例里那一项的说明。

## 采纳

:采纳: 2026-12-29，小光与小圈

我们按实际部署需要逐个适配环境。现有的 Linux 边界已经覆盖工作台，CI 也已经在 Linux 验收两种边界。其余环境等我们确实要用时再做，不为增加支持列表而提前维护一套适配器。

遇到具体机器，先照 :ref:`用哪一种边界：部署的人说，serve 核对` 验证现有选择；只有现有边界守不住所需的那一项，才照 :ref:`在 platforms 里干活` 考虑新译本。这次不增加平台承诺。
