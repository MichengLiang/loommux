"""内容仓：按摘要存放字节的一个目录（见 :ref:`二进制的值：大的挪到行外` 的“字节住在哪”）。

布局::

    <root>/sha256/ab/cdef…    一个摘要一个文件，写下以后不改
    <root>/staging/           暂存，与落位的文件在同一个文件系统里
    <root>/lock               打开它的进程在这里拿一把文件锁

方法都是阻塞的文件 IO；事件循环里的调用方经 ``anyio.to_thread`` 调它们。
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import shutil
import tempfile
import threading
from collections.abc import AsyncIterable, Awaitable, Callable, Collection, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import IO, Self

import anyio

from hypermorph.content.errors import ContentLockedError, ContentNotFoundError, MediaTypeError
from hypermorph.content.values import MEDIA_TYPE_PATTERN, Content

_CHUNK = 1024 * 1024

type Holder = Callable[[], Awaitable[Collection[str]]]
"""问一声就交回自己握着的摘要：内存之外还引用着内容的一方（存储的行），回收时一并问它。"""


class ContentStore:
    """一个内容仓：一个根目录，字节按 SHA-256 存放，写下以后不改。

    打开与关闭配成一对::

        with ContentStore(root) as contents:
            content = contents.put_bytes(data, "image/png")

    进入时建好目录、在根上拿一把文件锁，拿不到就以 :class:`ContentLockedError` 当场失败；上一次被硬杀留在暂存里的
    半截文件也在这时清掉，锁在手里，没有别人在写。退出时放下锁。

    :param root: 根目录，由应用给出，不在就建出来。整个应用都没有要活过进程的二进制时，它可以在 ``/dev/shm`` 那样的
        内存文件系统上。
    """

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)
        self._lock: IO[bytes] | None = None
        self.holders: list[Holder] = []
        # 每一次放进发一个序号，记下每份字节最后一次放进是第几号；回收比它，不比文件的修改时间（:ref:`二进制的值：大的挪到行外`
        # 的“宽限”）。根的文件锁让每一次放进都经过这里，所以内存里的这份就是全部。记序号、落位、查序号与删在同一把线程锁里：
        # 放进与回收的删在不同线程上，一次放进要么排在删之前（序号变了，不删），要么排在删之后（字节重新写下）。
        self._guard = threading.Lock()
        self._puts = 0
        self._last_put: dict[str, int] = {}

    def __enter__(self) -> Self:
        staging = self.root / "staging"
        staging.mkdir(parents=True, exist_ok=True)
        lock = (self.root / "lock").open("ab")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise ContentLockedError(self.root) from None
        self._lock = lock
        for leftover in staging.iterdir():
            leftover.unlink()
        return self

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None) -> None:
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def put_bytes(self, data: bytes, media_type: str) -> Content:
        """收下一份字节，交回它的引用；同样的字节已经在了就不再写。"""

        _check_media_type(media_type)
        digest = hashlib.sha256(data).hexdigest()
        with self._guard:
            if self._file(digest).exists():
                # 又有人放进同样的字节：记一个新序号，回收从这一次重新算宽限，免得刚交回的引用指向一份马上要删的字节。
                self._record(digest)
                return Content(sha256=digest, size=len(data), media_type=media_type)
        with self._staged() as (stream, staged):
            stream.write(data)
        self._settle(staged, digest)
        return Content(sha256=digest, size=len(data), media_type=media_type)

    def put_path(self, path: str | os.PathLike[str], media_type: str) -> Content:
        """把一个文件复制进来，交回它的引用。

        复制，不做硬链接：链接与调用方的文件共享同一份数据，对方之后改写那个文件，就改了一份写下以后不该变的字节。
        """

        _check_media_type(media_type)
        digest, size = hashlib.sha256(), 0
        with Path(path).open("rb") as source, self._staged() as (stream, staged):
            while chunk := source.read(_CHUNK):
                digest.update(chunk)
                stream.write(chunk)
                size += len(chunk)
        self._settle(staged, digest.hexdigest())
        return Content(sha256=digest.hexdigest(), size=size, media_type=media_type)

    async def receive(self, chunks: AsyncIterable[bytes], media_type: str) -> Content:
        """一块一块收下一份字节，边收边算摘要、边写进暂存，收完落位，交回它的引用。

        HTTP 上传用它：请求体一到就写，整份不进内存。写盘经 ``anyio.to_thread`` 离开事件循环。收到一半断了（连接断开、
        被取消），暂存里的半截随之删掉，不落位。
        """

        _check_media_type(media_type)
        digest, size = hashlib.sha256(), 0
        with self._staged() as (stream, staged):
            async for chunk in chunks:
                digest.update(chunk)
                size += len(chunk)
                await anyio.to_thread.run_sync(stream.write, chunk)
        await anyio.to_thread.run_sync(self._settle, staged, digest.hexdigest())
        return Content(sha256=digest.hexdigest(), size=size, media_type=media_type)

    def has(self, content: Content) -> bool:
        """这份字节在不在内容仓里。"""

        return self._file(content.sha256).is_file()

    def path(self, content: Content) -> Path:
        """这份字节的真实路径，交给 ffmpeg 一类要文件路径的工具；字节不在时路径上没有文件（先用 :meth:`has`）。"""

        return self._file(content.sha256)

    def read(self, content: Content) -> bytes:
        """读回这份字节。

        :raises ContentNotFoundError: 内容仓里没有它。
        """

        try:
            return self._file(content.sha256).read_bytes()
        except FileNotFoundError:
            raise ContentNotFoundError(content.sha256) from None

    @contextmanager
    def holding(self, holder: Holder) -> Iterator[None]:
        """登记一个内存之外还引用着内容的一方，离开时撤下（:ref:`二进制的值：大的挪到行外` 的“活多久”）。

        存储的行就是这样的一方：它是唯一读得到库的，回收要问它行里引用了哪些。没有回收在跑时登记了也不碍事。
        """

        self.holders.append(holder)
        try:
            yield
        finally:
            self.holders.remove(holder)

    # 下面几样只给回收与备份用，按摘要说话。

    def listing(self) -> dict[str, int]:
        """内容仓里的每份字节：摘要 → 它最后一次放进的序号；这次打开以来没有放进过的（上一个进程放进的）是 0。"""

        with self._guard:
            return {digest: self._last_put.get(digest, 0) for digest in (f"{part.name}{path.name}" for part in (self.root / "sha256").glob("??") for path in part.iterdir())}

    def remove(self, sha256: str, *, last_put: int) -> bool:
        """删掉一份字节，前提是它最后一次放进的序号仍是 ``last_put``：变了就是之后又有人放进同样的字节，它就留着。

        :returns: 删掉了没有。
        """

        with self._guard:
            if self._last_put.get(sha256, 0) != last_put:
                return False
            try:
                self._file(sha256).unlink()
            except FileNotFoundError:
                return False
            self._last_put.pop(sha256, None)
        return True

    def sync(self, sha256: str) -> None:
        """让这份字节落到盘上：文件与它所在的目录都 ``fsync``。引用它的行声明了活过断电时，存储在写行之前调它。"""

        target = self._file(sha256)
        for path, flags in ((target, os.O_RDONLY), (target.parent, os.O_RDONLY | os.O_DIRECTORY)):
            handle = os.open(path, flags)
            try:
                os.fsync(handle)
            finally:
                os.close(handle)

    def export(self, sha256s: Collection[str], destination: Path) -> Path:
        """把这几份字节拷进 ``destination``，布局与内容仓相同，拿回来放进一个内容仓的根就能用。

        先写进同一目录里的临时目录，写全了再改名挂上去。内容仓里已经没有的摘要跳过：那份引用在这里本来就读不回来。

        :raises FileExistsError: ``destination`` 已经在了。
        """

        if destination.exists():
            raise FileExistsError(f"{destination} already exists")
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=destination.parent, prefix=f".{destination.name}.", suffix=".partial"))
        try:
            for digest in sha256s:
                source = self._file(digest)
                if not source.is_file():
                    continue
                target = staging / source.relative_to(self.root)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            if destination.exists():
                raise FileExistsError(f"{destination} already exists")
            staging.rename(destination)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return destination

    def _file(self, digest: str) -> Path:
        return self.root / "sha256" / digest[:2] / digest[2:]

    def _staged(self) -> _Staged:
        if self._lock is None:
            raise RuntimeError(f"the content store {self.root} is not open; enter it with `with ContentStore(root):`")
        return _Staged(self.root / "staging")

    def _settle(self, staged: Path, digest: str) -> None:
        # 暂存与落位在同一个根下，改名是原子的：读者要么看不到这个摘要，要么看到写全的字节。
        # 两个调用方同时放进同一份字节时，后一次改名替换前一次，两份内容相同。
        target = self._file(digest)
        with self._guard:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged, target)
            self._record(digest)

    def _record(self, digest: str) -> None:
        # 调用方持着 _guard。
        self._puts += 1
        self._last_put[digest] = self._puts


class _Staged:
    """暂存里的一个临时文件：写完交给调用方落位，中途失败就删掉，不留半截。"""

    def __init__(self, directory: Path) -> None:
        handle, name = tempfile.mkstemp(dir=directory)
        self._stream = os.fdopen(handle, "wb")
        self._path = Path(name)

    def __enter__(self) -> tuple[IO[bytes], Path]:
        return self._stream, self._path

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None) -> None:
        self._stream.close()
        if error is not None:
            self._path.unlink(missing_ok=True)


def _check_media_type(media_type: str) -> None:
    if not re.fullmatch(MEDIA_TYPE_PATTERN, media_type):
        raise MediaTypeError(media_type)
