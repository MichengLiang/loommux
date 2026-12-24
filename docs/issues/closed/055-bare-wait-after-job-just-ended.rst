# 055 不点名的 wait：上一格交出去的作业在两次调用之间结束了，当场醒来交回上一页原样，结局到下一格才送到

:发现: 2026-12-19，小汤，shellwork 教程的读者实测（2026-12-19）照出，随后在子 kernel 上复现
:代码版本: ``2e52d95``
:性质: 缺陷
:影响: 照“待处理：接着等用 wait”去等的人白花一次调用，拿回一页过时的话；作业的结局与最长安静要到下一格才见到，下一次的预估没有数可照
:涉及: ``src/loommux/observer/conditions.py:83-94``、``src/loommux/observer/waiting.py:127-170``
:相关: loommux#053 修了还在跑的那一半

## 现象与复现

一格里的 ``shellwork.run()`` 在预估到了时交还，页上写着“待处理：接着等用 wait”。读的人照它调 ``wait``；作业恰好在这两次调用之间
结束时，``wait`` 当场醒来，交回的是上一页原样：页上还写着它在跑、还请人再 ``wait`` 一次，没有结局行。结局到下一格才以 📬 送到。

在一台子 kernel 上（句柄 ``复现台``），从主 kernel 驱动：

.. code-block:: python

   第一页 = await loommux.cell(复现台, 'j = shellwork.run("sleep 4; echo 完")', done_within=3, longest_quiet=3)
   await anyio.sleep(4)          # 作业在这段时间里结束：模型两次调用之间本来就隔着几秒
   第二页 = await loommux.wait(复现台, done_within=6)
   第三页 = await loommux.cell(复现台, "1 + 1")

.. code-block:: text

   【第一页】 reached
   Out[1] · 2.6 s:
   <Job %1 running 2s · 最后输出 2s 前 · command='sleep 4; echo 完'>
   → %1 待处理：接着等用 wait · .wait(还要几秒) 在格子里等 · .background(还要几秒) 放后台 · .cancel() 停掉

   【接着 wait】 reached
   Out[1] · 2.6 s:
   <Job %1 running 2s · 最后输出 2s 前 · command='sleep 4; echo 完'>
   → %1 待处理：接着等用 wait · .wait(还要几秒) 在格子里等 · .background(还要几秒) 放后台 · .cancel() 停掉

   【下一格】 reached
   Out[2] · 20 ms:
   2
   <notice>
   📬 watch %1 · 1.5 s:
   %1 · 退出码 0 · 耗时 4s
   </notice>

2026-12-19 的读者实测里它是这样撞上的（一位没读过 shellwork 教程的 Agent 照教程把 ``just test`` 跑三遍）：第一遍 48 秒，第二遍照教程
“上一次的耗时加几秒或一成”写 ``done_within=53``，这一遍实际 52.81 秒；``run()`` 在预估之前半秒交还，页是
``Out[3] · 52.5 s:`` 与“%2 待处理”，作业已经走到 100%。接着 ``wait(done_within=6)`` 交回的页与上一页一字不差。他看了一眼才知道作业已经以
退出码 0 结束，结局行到下一格的页末才见到；交第三遍时没有第二遍的结局行可照，最长安静只好沿用第一遍的。教程说的“估短了，作业成了待处理，
接着等一次就接上”，这一次没接上。

照规矩估的预估本来就贴着实际（那三遍是 48、53、62 秒），“交还时作业只差一点”不是稀罕事。

## 原因

读代码得出，复现与之相符，没有逐步跟过：主壳空着时，不点名的 ``wait`` 等 ``left_waiting`` 选出的监视，它只选还在跑的
（``alive``）。作业已经结束，选出来是空的，于是照“什么都没有可等”立即醒，画最近一格；那一格的输出是它结束时写下的字，自然还是
“running”与“待处理”。在两格之间结束、没人等到的结局归下一格的页以 📬 送（:ref:`约定与安灯：活过了等待的监视`），``wait`` 的这一页不带它。

loommux#053 修的是“还在跑的接不上”；这是同一处剩下的一半：刚结束、结局还没送到的。

## 修复要守住的

* 读过“待处理：接着等用 wait”、接着不点名 ``wait`` 的人，这一页上要么等到它，要么见到它已经结束的结局；不把写着“running”的上一页原样交回。
* 结局只送一次：``wait`` 的页画了它，下一格的页不再以 📬 送。
* 主壳上有格子在跑时，照旧等那一格。
* 没有还在跑的、也没有结束了还没送到的，照旧立即醒，说 kernel 此刻怎样。
* Python 协程登记的监视在两次调用之间结束，同样。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/055-bare-wait-after-job-just-ended.rst``）

``left_waiting`` 选的原来只有还在跑的，现在连结束了而结局还没送到的也算（``observer/conditions.py`` 的 ``undelivered``，与以 📬 送信的同一个判断，
``page.py`` 也改用它）。选进来就当场醒，那一页照点名等它时那样画出结局，画了就记作送到，下一格不再送。一起选进来的还有在跑的时，那一页也画它们的进度。
设计在 ``docs/explanation/waiting.rst`` 的“接着等：不点名的 wait”。

新增测试：``tests/observer/test_conditions.py`` 一条（结束了没送到的选、送到了的与被取消的不选），``tests/in_kernel/test_watches.py`` 一条真 kernel 的
（两次调用之间结束，``wait`` 画出结局，下一格不再送）；都先红过。真的 shellwork 作业与 Python 协程照记录里的复现各走过一遍。
