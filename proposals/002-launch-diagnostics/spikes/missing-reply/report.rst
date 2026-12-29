# 只看异常类型与文字，能不能定位缺的是哪一个回答？

:做于: 2026-12-29，小圈
:代码版本: ``56fe5f9``
:对象: loommux bb027d0，jupyter_client 8.10.0

## 怎样重跑

工作台 Python 在项目根运行，约 0.2 秒。只用替身通道，不起守护者。首轮把等待改成零以立即到达超时分支；control 用真实收信方法在轮询到期时抛的 ``queue.Empty``。

.. code-block:: python

   from queue import Empty
   from unittest.mock import AsyncMock, Mock

   import anyio
   import jupyter_client
   from loommux.keeper.life.process import KernelProcess

   async def probe() -> None:
       for lose in ('shell', 'iopub'):
           fake = Mock()
           fake.parent = jupyter_client.KernelManager()
           fake._async_is_alive = AsyncMock(return_value=True)
           if lose == 'shell':
               fake.shell_channel.get_msg.side_effect = Empty
           else:
               fake.shell_channel.get_msg.return_value = {'msg_type': 'kernel_info_reply'}
               fake.iopub_channel.get_msg.side_effect = Empty
           try:
               await jupyter_client.KernelClient._async_wait_for_ready(fake, timeout=0)
           except RuntimeError as exc:
               print(lose, repr(exc), fake.iopub_channel.get_msg.call_count)
       for step in (KernelProcess._open_subshell, KernelProcess._kernel_info):
           fake = Mock()
           fake.client.get_control_msg = AsyncMock(side_effect=Empty)
           try:
               await step(fake)
           except Empty as exc:
               print(step.__name__, repr(exc), fake.client.get_control_msg.await_args)

   anyio.run(probe)

## 结果

shell 不回时 IOPub 被问 0 次；shell 已回而 IOPub 没消息时被问 1 次。两者外面同为 ``RuntimeError: Kernel didn't respond in 0 seconds``。申请子壳和查版本都传入 ``timeout=30``，两处异常同为 ``Empty``，正文都是空串。

## 说明不了什么

这只能说明失败文案的信息损失，不说明当晚哪条通道出错，也没有模拟网络、测启动开销或证明真实时限正好 30 秒。日志里的四条回溯是另一份历史证据；本实验不读取使用者的日志。
