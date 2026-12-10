"""内容仓的错误。后两种会经 HTTP 过线，远端还原成同一种异常（:ref:`错误与取消：执行、等待和结果各有归属`）。"""

from __future__ import annotations

from pathlib import Path


class ContentLockedError(RuntimeError):
    """内容仓的根被另一个进程占着：一个根同一时刻只归一个进程，两个进程各自回收会删掉对方正在用的字节。

    :ivar root: 被占着的根目录。
    """

    def __init__(self, root: Path) -> None:
        super().__init__(f"the content store {root} is held by another process; one root belongs to one process at a time")
        self.root = root


class ContentNotFoundError(LookupError):
    """内容仓里没有这份字节：摘要写错了，或者它没有值再引用、已经回收（见 :ref:`二进制的值：大的挪到行外`）。经 HTTP 是 404。

    :ivar sha256: 给出的摘要。
    """

    def __init__(self, sha256: str) -> None:
        super().__init__(sha256)
        self.sha256 = sha256

    def __str__(self) -> str:
        return f"no content {self.sha256} in the content store"


class MediaTypeError(ValueError):
    """说给内容的类型不是 ``type/subtype``：它会原样写进下载时的 ``Content-Type`` 头，参数、空白与换行都不该进去。经 HTTP 是 400。

    :ivar media_type: 给出的类型。
    """

    def __init__(self, media_type: str) -> None:
        super().__init__(media_type)
        self.media_type = media_type

    def __str__(self) -> str:
        return f"{self.media_type!r} is not a media type: write type/subtype without parameters, for example image/png"
