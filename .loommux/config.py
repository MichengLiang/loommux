"""守护者的配置：在这棵目录树里起守护进程，它往上找到的最近的 .loommux/ 就是这里；命令行在树里敲，也从这里读它听在哪里。

普通名字就是设置：去掉一行前面的 # 再改值。以 _ 开头的名字、导入的模块、定义的函数是这个文件自己的，不读；别的名字一个
不认识，守护者就不启动。这个文件与 startup/ 在守护者启动时读一次，改了要重启守护者。

startup/ 里名字以 .py、.ipy 结尾的文件，按名字的顺序，每个 kernel 开机与重启时执行。
"""

# 守护者听在哪个地址；IPv6 也可以，例如 "::1"。
# host = "127.0.0.1"

# 端口；0 由系统挑一个空着的（托管它的程序配 serve --announce 读实际的那一个）。
# port = 8811
# 这一份是 kernel-wait 开发用的：每天用的守护者在 workbench 根上，听默认的 8811。
port = 8812

# 自动回收的初值：组到一条筛选，形状与页面上“设为自动回收”存下的相同；没写的组不自动收。运行中在页面上改，不写回这里。
# recycle_when = {}
# 例如没人声明过在场的一组，最后操作超过 4 小时的收掉：
# recycle_when = {"undeclared": {"idle_minutes": 240, "away_minutes": None, "running": "exclude"}}

# 终端上的日志从哪一级起印：debug、info、warning、error。日志文件总是从 info 记起。
# log_level = "info"

# 日志文件的目录，相对路径按这个 .loommux/ 解析；None 不落盘。文件是 daemon.jsonl，JSON 一行一条。
# log_dir = "logs"

# 日志按天滚动（过零点换一个文件），留几天。
# log_keep_days = 30
