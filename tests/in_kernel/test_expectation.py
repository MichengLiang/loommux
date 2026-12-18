"""交格子时说的两个预估随 execute_request 交进 kernel（:ref:`期限往里说一层`）。

kernel 里在前台等命令的代码（shellwork 的 ``run()``）照 workbench 的第三条约定读它；这里只证明它到了：写了的是写的，没写的是默认的，
一眼不带。
"""

from keepers import KernelFactory

import loommux

_READ = "get_ipython().kernel.get_parent()['metadata'].get('application/vnd.workbench.expectation')"


async def test_the_two_expectations_reach_the_kernel_in_the_execute_request(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        written = await loommux.cell(build, _READ, done_within=31, longest_quiet=6)
        assert written.output.strip() == "{'done_within': 31.0, 'longest_quiet': 6.0}", written
        # 格子头里写的也一样；没写的那一个是默认的 10 秒：观察者这一次就照它等。
        headed = await loommux.cell(build, f"%%loommux --done-within 42\n{_READ}")
        assert headed.output.strip() == "{'done_within': 42.0, 'longest_quiet': 10.0}", headed
        # 一眼不是格子，没有要跟着的前台等待。
        glance = await loommux.look(build, f"print({_READ})")
        assert glance.output.strip() == "None", glance
