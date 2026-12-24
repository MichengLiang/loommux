"""守护者：宿主持有的应用，以及它打开的对象、监督、读数与回收；在守护者进程里跑。

``application`` 把下面三组装起来，``daemon_object`` 申请与回收；三组是 ``life``、``housekeeping``、``kernel_object``，方向只往下（:ref:`keeper 里的三组`）。
不认得门，也不认得观察者与 kernel 里的代码。
"""
