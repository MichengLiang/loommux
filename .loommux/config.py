"""守护者的配置：在这棵目录树里起守护进程，它往上找到的最近的 .loommux/ 就是这里；命令行在树里敲，也从这里读它听在哪里。

注释掉的那一行写的是默认值，不改就不用动；要改，去掉那一行前面的 # 再改值。以“例如”开头的那一句下面是一个例子，要用它，
去掉例子那一行的 #。

模块级的名字就是设置；以 _ 开头的名字、导入的模块、定义的函数与类是这个文件自己的，不读。出现任何一个不认识的名字，或者
值不对，守护者就不启动，原因写在 stderr。这个文件在守护者启动时读一次，改了要重启守护者。

startup/ 里名字以 .py、.ipy 结尾的文件是开机文件，按名字的顺序，每个 kernel 开机与重启时执行。有哪些文件，守护者启动时看
一次：加、删文件要重启守护者。文件的内容每个 kernel 开机时现读：改一个已有的文件，重启那个 kernel 就生效。
"""

# 守护者听在哪个地址；IPv6 也可以，例如 "::1"。
# host = "127.0.0.1"

# 端口；0 由系统挑一个空着的（托管它的程序配 serve --announce 读实际的那一个）。
# port = 8811
# 这一份是 kernel-wait 开发用的：每天用的守护者在 workbench 根上，听默认的 8811。
port = 8812

# 自动回收：组名 → 一条筛选；默认 {}，什么都不自动收。
# 组名两个："declared" 是有人声明过在场的那几家（MCP 会话、kernel-wait attend、presence heartbeat 踩过的），"undeclared" 是没声明过的。
# 一条筛选三个键："idle_minutes" 最后操作超过几分钟；"away_minutes" 这一家此刻没人按住、离开超过几分钟，只能写给 "declared"；
# "running" 在跑的怎样对待："exclude" 不收，"include" 也收，"only" 只收在跑的。
# 两个时间至少写一个，不按它判的写 None；都写时两个都到了才收。
# 这里写的是守护者启动时的那一份；运行中在页面上改，只活到守护者重启。
# recycle_when = {}
# 例如没人声明过在场的那几家，最后操作超过 4 小时的收掉，在跑的不收：
# recycle_when = {"undeclared": {"idle_minutes": 240, "away_minutes": None, "running": "exclude"}}

# 终端上的日志从哪一级起印：debug、info、warning、error。日志文件总是从 info 记起。
# log_level = "info"

# 日志文件的目录，相对路径按这个 .loommux/ 解析；None 不落盘。文件是 daemon.jsonl，JSON 一行一条。
# log_dir = "logs"

# 日志过零点换一个文件；今天这一份之外，再留几份旧的。
# log_keep_days = 30
