"""命令行与守护进程的入口（``cli.py``、``serving.py``、``__main__.py``）：同一个程序的两头。

命令行是信使，一次一个请求：用法与帮助在进程内跑（``run``、``never_connect``），要守护进程的共用一台（``daemon_url``），都在 ``test_cli.py`` 里。入口的测试起
真的 ``loommux serve``，配置目录用 ``configs.config_dir`` 写一份临时的：在项目里往上找，找到的是开发用的那一份。
"""
