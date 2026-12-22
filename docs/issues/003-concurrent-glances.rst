# 003 两位读者同时看一眼同一个 kernel，后来的被拒收

:发现: 2026-11-30，小汤，量命令行并发开销时撞见
:代码版本: ``3b4cdea``
:性质: 愿望
:影响: 几位读者（几个 Agent、命令行并发）同时看同一个 kernel 时，后来的拿到 409，要自己重试
:复测: ``f9ecf5a`` 上没有变，仍先不做，小亮 2026-12-22 说继续放着。守护者 2026-12-03 到 12-22 的日志：看一眼 656 次，因为上一眼还没看完被拒 4 次（12-05 同一台上隔 6 秒的两下，12-14 凌晨两台上各一下），12-14 以后没有再撞上。以前记的 386 次里 2 次数到 12-13

## 现象与复现

守护进程开着、kernel ``perf`` 空闲时，四个进程同时打 ``POST /kernels/perf/look``，请求体
``{"source": "import time; time.sleep(0.3); 1"}``（2026-11-30）：

.. code-block:: text

   409 look is unavailable: 正在看 look-171，等它看完再看
   409 look is unavailable: 正在看 look-171，等它看完再看
   200 看一眼 · 303 ms: | 1
   409 look is unavailable: 正在看 look-171，等它看完再看

复现脚本（2026-11-30 晚在 loommux（当时叫 kernel-wait）``ed1d08d`` 上跑过，结果同上，那一眼的编号是 ``look-1``；
2026-12-08 照现在的命令行与环境变量改写，重跑结果相同）：

.. code-block:: python

   """loommux#003 的复现：kernel 空闲时，四位读者同时看一眼同一个 kernel。

   在 workbench 根目录跑：``uv run --package loommux python 003-glances.py``。守护进程开在临时目录里，跑完与 kernel 一起收掉。
   """

   import json
   import os
   import shutil
   import signal
   import subprocess
   import tempfile
   from pathlib import Path

   LOOMMUX = shutil.which("loommux")

   # 临时配置目录：端口由系统挑（port = 0），读 --announce 报的那一行地址，不先探端口（见 loommux#002 的测量脚本）。
   place = Path(tempfile.mkdtemp(prefix="loommux-003-"))
   (place / ".loommux").mkdir()
   (place / ".loommux" / "config.py").write_text('host = "127.0.0.1"\nport = 0\nlog_dir = None\n', encoding="utf-8")
   daemon = subprocess.Popen([LOOMMUX, "serve", "--config", str(place / ".loommux"), "--announce"], cwd=place, stdout=subprocess.PIPE, text=True)
   url = daemon.stdout.readline().strip()
   # 在 kernel 里跑时命令行先连这台 kernel 的守护者：去掉 LOOMMUX_KERNEL，只认这里给的地址。
   env = {key: value for key, value in os.environ.items() if key != "LOOMMUX_KERNEL"} | {"LOOMMUX_URL": url}
   try:
       subprocess.run([LOOMMUX, "daemon", "create", "--name", "perf"], env=env, check=True, capture_output=True)
       subprocess.run([LOOMMUX, "wait", "perf", "--wait", "60", "--silence", "60"], env=env, check=True, capture_output=True)
       # 每一眼睡 0.3 秒：四个请求几乎同时到，第一眼还没看完，后来的就撞上它。
       body = json.dumps({"source": "import time; time.sleep(0.3); 1"})
       look = ["curl", "-s", "-w", r"\n%{http_code}", "-X", "POST", "-H", "content-type: application/json", "-d", body]
       readers = [subprocess.Popen([*look, f"{url}/kernels/perf/look"], stdout=subprocess.PIPE, text=True) for _ in range(4)]
       for reader in readers:
           *page, status = reader.communicate()[0].splitlines()
           print(status, " | ".join(page))
   finally:
       daemon.send_signal(signal.SIGTERM)
       print("守护进程退出码", daemon.wait(timeout=60))

## 原因

``kernel.py:388-391`` 的守卫在最近一眼还没看完时拒收，注释写着理由：槽位只有一个（``glance``、``glance_output``，
``kernel.py:184-187``），后来的一眼没有地方显示。kernel 那一侧处理得过来：一眼走这一生的子壳（``process.py:131-149``，
开机时 ``process.py:177`` 开一个），子壳是 ipykernel 里的一条线程，收到的请求按顺序一条一条执行（JEP 91 的子壳模型；
没有单独实测并发送进子壳的顺序）。拦下后来者的是槽位的形状，不是 kernel 的能力。

## 方向

小亮的看法（2026-11-30）：看一眼的前提是大家都是成年人，名字就说了它是瞬时的事（看反射、查一个值）；大家各有自己的
kernel，许多人频繁看同一个 kernel 的需要眼下没有，真有时加一个简单的队列就好。

推到的形状，供需要时接着推：

* 像 Redis：单线程执行，命令排队一条条跑，每条都该快；慢的一条挡住后面所有人，靠文档与 ``SLOWLOG`` 让人看得见。主壳是
  写的通道（格子改命名空间），子壳是读的通道，一眼是一次查询。
* 槽位从一个变成按票号排的一小列：每一眼有自己的票号与输出，监督按顺序发给子壳，排队交给子壳那条线程。
* 结果归问的人：等的一方按自己的票号等（``glance_finished(ticket)`` 本来收票号），读回自己那一份；整列大家都看得到，像
  查询日志。
* 被挡住的人看得见挡在前面的那一眼：那一页写明前面排着哪一眼、跑了多久。卡住的一眼仍只能重启。
* 还要定的：看完的一眼留多久。等的人通常在它看完的那一刻就醒，简单的保留规则多半够用。

## 修复要守住的

* 一眼照旧不进历史、不推进执行计数、``_`` 不变，前台忙时照样能看。
* 每位读者醒来那一页画的是自己那一眼的输出，不是别人的。
* 排在后面的一眼，被挡住的原因看得见。
* 卡住的一眼由重启收场；中断打不断子壳里的执行（设计文档“看一眼”）。
