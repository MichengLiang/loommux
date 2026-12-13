"""宿主：连进来的是本机上的哪个进程（:ref:`在场：有人一直踩，就别收` 的“按住的是谁”）。

门看得见连接的对端地址，不许碰操作系统；问操作系统的在守护者这一侧，所以这一句话单住在这里，门来问。
"""

from __future__ import annotations

from collections.abc import Sequence

import anyio

from loommux.platforms.keeper import native


async def host_at(peer: Sequence[str | int] | None) -> int | None:
    """对端地址（ASGI 的 ``scope["client"]``）背后的进程号；没有地址、不在本机、读不到时为 None。

    连接开着时才问得到。在线程里问：扫一遍连接要几毫秒，不占守护者的事件循环。
    """

    if peer is None:
        return None
    host, port = peer
    return await anyio.to_thread.run_sync(native.client_at, str(host), int(port))
