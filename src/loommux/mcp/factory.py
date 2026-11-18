"""Build MCP tools that consume the protocol-neutral IPython session."""

from __future__ import annotations

import asyncio
import functools
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

from fastmcp import Context, FastMCP
from fastmcp.server.http import StarletteWithLifespan
from fastmcp.tools import ToolResult

from loommux.cell_header import DEFAULT_SILENCE_SECONDS, DEFAULT_WAIT_SECONDS, CellHeaderError, read_cell_header
from loommux.config import LoommuxConfig
from loommux.mcp.control import install_control_routes
from loommux.mcp.lease_ping import install_lease_aware_ping_handler
from loommux.mcp.result import ResultMode, make_tool_result
from loommux.mcp.stream_presence import StandaloneStreamPresence
from loommux.resource import (
    ConnectionRegistry,
    KernelNotFoundError,
    KernelRequest,
    KernelResourceManager,
    LeasePolicy,
    LeasePolicyManager,
    RequestMode,
    ResourceManagerError,
    ResourceRoutingError,
    connection_request,
    resolve_client,
    resolve_policy_generation,
)
from loommux.session import IPythonSession
from loommux.workspace_resolver import WorkspaceConfigError, resolve_workspace_launch

# Claude Code persists text results above 50,000 characters to a file unless the
# tool declares its own ceiling. Tools that deliver an execution's full body opt in
# to a higher host ceiling; loommux's own delivery policy is unchanged.
_FULL_BODY_TOOL_META = {"anthropic/maxResultSizeChars": 200_000}


def cell_request(freeform: str) -> KernelRequest | None:
    """The main kernel a cell's header moves its session to, for the call that submits it.

    ``--kernel`` is not a request: it forwards one cell from whichever main
    kernel the session works in. An invalid header names nothing here; the
    session reports it without allocating an execution.
    """
    try:
        header = read_cell_header(freeform)
    except CellHeaderError:
        return None
    if header.attach is None:
        return None
    return KernelRequest(header.attach, RequestMode.ATTACH, create=header.create)


class _LoommuxMCP(FastMCP):
    """A FastMCP server whose HTTP application reports stream presence.

    ``run_http_async`` builds its application through ``http_app`` as well,
    so tests and the installed command observe streams the same way.
    """

    def __init__(
        self,
        name: str,
        *,
        lifespan: Callable[[FastMCP], AbstractAsyncContextManager[dict[str, Any]]],
        connections: ConnectionRegistry,
    ) -> None:
        super().__init__(name, lifespan=lifespan)
        self._connections = connections

    # The arguments pass through untouched: run_http_async calls this with
    # keywords, and a FastMCP minor release that adds an http_app option must
    # keep working, so a pass-through is the one place Any is the honest type.
    def http_app(self, *args: Any, **kwargs: Any) -> StarletteWithLifespan:  # noqa: ANN401
        app = super().http_app(*args, **kwargs)
        app.add_middleware(StandaloneStreamPresence, connections=self._connections)
        return app


def create_mcp(result_mode: ResultMode, *, control_url: str | None = None, config: LoommuxConfig | None = None) -> FastMCP:
    """Build one MCP server whose tools consume selected kernel resources.

    ``control_url`` is the origin of this server's HTTP control plane as its
    kernels reach it; every kernel learns it at start. ``config`` is what the
    ``--config`` directory says; without one every setting has its default.
    """

    configured = config or LoommuxConfig()
    manager: KernelResourceManager | None = None
    connections = ConnectionRegistry()

    async def call(
        tool_name: str,
        ctx: Context,
        operation: Callable[[IPythonSession], dict[str, Any]],
        *,
        cell: KernelRequest | None = None,
        replaces_kernel: bool = False,
    ) -> ToolResult:
        """Run ``operation`` in the main kernel of the calling session.

        ``cell`` is the ``--attach`` of a submitted cell's header, which
        applies on every call and over a connection header.
        """
        selected_manager = manager
        if selected_manager is None:
            status = {
                "ok": False,
                "status": "resource_manager_not_started",
                "message": "kernel resource manager is not started",
            }
            return make_tool_result(tool_name, status, result_mode)
        try:
            client = resolve_client(ctx)
            request = cell or connection_request()
            request_context = ctx.request_context
            if request_context is not None and request_context.request is None:
                # No HTTP request means stdio or an in-process client: the
                # session lives exactly as long as this server process.
                connections.bind_to_process(client.client_id)
            generation = resolve_policy_generation()
            policy: LeasePolicy | None
            if generation is None:
                policy = await selected_manager.policy_manager.current()
            else:
                policy = await selected_manager.policy_manager.generation(generation)
            if policy is None:
                raise ResourceRoutingError(f"server does not know lease policy generation {generation}")
            async with selected_manager.operation(
                client,
                policy,
                request=request,
                replaces_kernel=replaces_kernel,
            ) as admission:
                # Every result, whatever the tool, ends with the notices no
                # result has delivered yet (kernel-environment-design 6.3).
                status, notices = await asyncio.to_thread(lambda session: (operation(session), session.take_notices()), admission.resource.session)
            if notices:
                status = {**status, "notices": notices}
            if admission.binding is not None:
                status = {**status, "binding": admission.binding.as_dict()}
            if tool_name == "status":
                status = {**status, "kernel_name": admission.resource.name}
            verdict = await selected_manager.client_verdict(client.client_id)
            if verdict is not None and verdict.standing.alert:
                status = {
                    **status,
                    "lease_alert": {
                        "standing": verdict.standing.value,
                        "fallback_window_seconds": verdict.window_seconds,
                    },
                }
        except KernelNotFoundError as exc:
            status = {
                "ok": False,
                "status": "kernel_not_found",
                "message": str(exc),
            }
        except (ResourceManagerError, ResourceRoutingError) as exc:
            status = {
                "ok": False,
                "status": "resource_unavailable",
                "message": str(exc),
            }
        return make_tool_result(tool_name, status, result_mode)

    @asynccontextmanager
    async def lifespan(_server: FastMCP) -> AsyncIterator[dict[str, Any]]:
        nonlocal manager
        try:
            resolution = resolve_workspace_launch(configured.resolve_workspace)
        except WorkspaceConfigError as exc:
            raise RuntimeError(f"loommux workspace initialization failed: {exc.status}") from exc
        settings = configured.settings
        policy_manager = LeasePolicyManager(
            initial_mode=settings.lease_mode,
            private_activity_timeout_seconds=settings.private_activity_timeout_seconds,
            named_activity_timeout_seconds=settings.named_activity_timeout_seconds,
            heartbeat_interval_seconds=settings.heartbeat_interval_seconds,
            heartbeat_timeout_seconds=settings.heartbeat_timeout_seconds,
            connection_grace_seconds=settings.connection_grace_seconds,
        )
        manager = KernelResourceManager(
            resolution.workspace,
            resolution.workspace_resolution,
            session_factory=functools.partial(IPythonSession, startup_directory=configured.startup_directory),
            policy_manager=policy_manager,
            connections=connections,
            sweep_interval_seconds=settings.sweep_interval_seconds,
            orphan_grace_seconds=settings.orphan_grace_seconds,
            control_url=control_url,
        )
        await manager.start()
        try:
            yield {"resource_manager": manager}
        finally:
            await manager.stop()
            manager = None

    mcp = _LoommuxMCP(
        "loommux persistent IPython session",
        lifespan=lifespan,
        connections=connections,
    )
    install_lease_aware_ping_handler(mcp, lambda: manager)
    install_control_routes(mcp, lambda: manager)

    @mcp.tool(output_schema=None, meta=_FULL_BODY_TOOL_META)
    async def run_cell(freeform: str, ctx: Context) -> ToolResult:
        """向持久 IPython kernel 提交一个 IPython cell。

        请你使用 IPython 的思想来优雅使用本系列工具。

        输入
        ----

        一格 IPython cell，变量、导入和其他 namespace 状态与当前持久 IPython 会话中的后续 cell 共享。

        loommux cell magic
        ------------------

        cell 第一行写 ``%%loommux``，给这一次调用加参数；选项只作用于这一个 cell，
        下一行可以接另一个 cell magic，例如 ``%%bash``::

            %%loommux --wait 260 --silence 35
            %%bash
            pnpm exec playwright test

        等待有两个计时器，对应 HTTP 客户端的总超时与 read timeout（CI 里是 job timeout 与 no_output_timeout）：

        ``--wait SECONDS``：这次调用最多等多久；
        ``--silence SECONDS``：cell 连续这么久没有任何输出就提前返回，从提交起计，每来一条输出就重新计时。

        cell 跑完立即返回；计时器先到时，结果写明 running 与原因，附最后几行输出。
        到点只交还控制权，cell 照常运行：接着用 ``wait`` 等（同样两个计时器），或 ``read_output``、``interrupt``。

        不写时两个都是 10 秒，几秒内结束的 cell 不用写。要跑更久，就按这次具体在跑的东西估两个整数秒，
        不写 30、120、600 这类凑整的数：``--wait`` 是略高于预期、超过就该回来看看的上限；
        ``--silence`` 是健康运行里两行输出之间最长的间隔。上面的 e2e 上次跑了 212 秒，最慢的用例 23 秒；
        训练 12 个 epoch、每个约 280 秒才打一行时，写 ``--wait 3500 --silence 320``。
        只写 ``--wait`` 时静默仍是 10 秒，安静的长任务会在 10 秒处先回来。

        每个结果第一行写着这次执行跑了多久，如 ``In [7] · 54.3 s:``，还在跑时是从提交到现在；
        下一次估计照着它修正。

        ``--full-output``:让本次 execution 在终态时返回完整 combined 正文，突破默认 8,192-token 阈值限制；
        在明确需要完整阅读某些文件、资料时使用，避免反复阅读的开销。

        ``--kernel NAME`` 写另一个 kernel 的名字，把这个 cell 交给它::

            %%loommux --kernel build --wait 75 --silence 25
            %%bash
            uv run pytest

        ``build`` 是这个会话主 kernel 名下的子 kernel，不存在时首次使用就开出，
        跟着主 kernel 活、跟着它回收；子 kernel 的名字只在各自的主 kernel 名下唯一，
        别的主 kernel 名下的写全称 ``/主kernel名/build``。
        这个 cell 就是 ``loommux.create("build")`` 再在它上面 ``run_cell``，在这里等它、接着它的输出；
        所以中断这个 cell，build 的这次执行也被中断。
        每个 kernel 里都有 ``loommux``：守护进程的客户端，好比 ``docker`` 命令之于 dockerd。
        守护进程管 kernel 的生死与名字：列出、查找、开子 kernel、改名、回收；
        ``loommux["build"]`` 取到的 kernel 有与这组工具同名同参的方法，你对主 kernel 做的事，对任何一台都能做。
        细节在对象上：``loommux?``、``help(loommux)``。

        什么时候用呢？
        1. 同时想利用Kernel本身（如果Shellwork合适优先使用）去跑长任务的同时，还想要使用主Kernel去做别的事情使用。
        2. 想要保持主Kernel命名空间干净，临时去子Kernel做探索、尝试、测试……完成后回收临时Kernel。
        如果你要做的事情本身就是阻塞当前的这个任务，那么请只使用主Kernel.

        主 kernel
        ---------

        第一个 cell 用 ``--attach 名字 --create`` 给它命名意味着向 loommux 申请持久资源，最长24小时动态刷新。
        名字必须使用描述这次任务的一个短语，不带空格::

            %%loommux --attach 主kernel绑定设计 --create
            import pandas as pd

        ``--attach 名字`` 可重新切换会曾命名到的持久资源。
        任务变了，在任意 cell 里顺手写 ``loommux.rename(loommux.self, "新名字")``。

        如果想更换新的Kernel，那么请重启即可。
        如果想让Kernel的名字与当前任务对齐，那么重命名即可。
        如果想使用不同隔离的Kernel，那么使用子Kernel即可。
        如果你已经有了主Kernel，此时再attach创建新的，那么你旧的这个主Kernel将会被回收，包括旧的主Kernel以及它所有的子Kernel将会全部被回收哟。

        图像展示
        --------

        使用 IPython ``display()`` 即可看图, 对 PNG、JPEG、WEBP 或单帧 GIF 图像有效

        执行编号与后续操作
        --------------------

        提交成功可以获得一个 ``execution``。后续工具使用它定位当前持久 IPython 会话中的这次执行。

        Args:
            freeform: 原始 IPython cell 源码文本。

        Returns:
            已接受 execution 的当前状态；完成的小输出直接进入模型内容，
            running 或 token 受限状态给出 ``execution`` 与省略原因。
        """
        return await call("run_cell", ctx, lambda session: session.run_cell(freeform), cell=cell_request(freeform))

    @mcp.tool(output_schema=None)
    async def status(ctx: Context) -> ToolResult:
        """返回 workspace、kernel 与最近执行记录的观察状态。

        状态范围
        --------

        还返回当前 IPython 工作台启动时解析的 workspace、其
        ``workspace_resolution`` 来源类别、Python 解释器、kernel PID、kernel 是否已启动，以及 kernel 是否正忙。
        ``workspace_resolution`` 只能是 ``launch_cwd`` 或``explicit_config``；
        忙碌时 ``current_execution`` 是正在运行的正整数执行编号；
        空闲时 ``recent_execution`` 是最近一次被接受的执行编号。

        IPython 通过原生 ZMQ 协议连接，拥有完整能力。

        Returns:
            当前 IPython 工作台与 kernel 的状态快照。
        """
        return await call("status", ctx, lambda session: session.status())

    @mcp.tool(output_schema=None)
    async def execution_status(ctx: Context, execution: int | None = None) -> ToolResult:
        """返回一个 execution 的状态与元数据。

        选择规则
        --------

        提供 ``execution`` 时，只选择该正整数记录。省略时，先选择当前
        running 记录；不存在 running 记录时，选择最近一次被接受的记录；
        两者都不存在时返回 ``execution_not_found``。

        Args:
            execution: 要查看的正整数执行编号。

        Returns:
            选中记录的 ``execution``、status、时间戳、提交时 kernel 元数据、
            输出总行数、Unicode code point 字符数、UTF-8 字节数、输出省略原因
            与错误摘要。
        """
        return await call("execution_status", ctx, lambda session: session.execution_status(execution))

    @mcp.tool(output_schema=None)
    async def read_output(
        ctx: Context, execution: int | None = None, stream: str = "combined", line_range: str | None = None, max_chars: int | None = None
    ) -> ToolResult:
        """读取一个 execution 的指定输出流。

        选择与流
        ----------

        ``execution`` 的选择规则与 ``execution_status`` 相同。``stream``
        只能为 ``combined``、``stdout``、``stderr``、``result`` 或
        ``traceback``。

        行坐标
        ------

        ``line_range`` 形如切片 ``start:stop``：两端都是行号，都含在范围内，
        端点都可以省略，省略即到边界，所以 ``:`` 就是整个流。``:10`` 读前
        10 行，``-10:`` 读后 10 行，``2:4`` 读第 2 到第 4 行，``3:3`` 只读第 3 行。

        负数按行号从尾部数，两端照样都含：``:-3`` 是到倒数第三行为止，不是去掉
        末三行。所选范围的全部行一次返回，不必切成连续的小段。

        Args:
            execution: 要读取的正整数执行编号。省略时使用当前记录，随后
                使用最近记录。
            stream: 输出流；默认 ``combined``，其余值为 ``stdout``、``stderr``、
                ``result`` 与 ``traceback``。
            line_range: 行坐标 ``start:stop``，与切片同形；两端都含，
                ``:`` 是整条流。
            max_chars: 每个返回行允许显示的最大字符数；必须为正数。超出
                部分只在响应中裁切，不改变已保存文本或行坐标。

        Returns:
            所选流的文本、总行数、返回行数及范围外省略行数。
        """
        return await call("read_output", ctx, lambda session: session.read_output(execution, stream, line_range, max_chars))

    @mcp.tool(output_schema=None)
    async def search_output(
        ctx: Context,
        query: str,
        execution: int | None = None,
        stream: str = "combined",
        query_mode: str = "auto",
        context_before: int = 0,
        context_after: int = 0,
        ignore_case: bool = False,
        max_chars: int | None = None,
    ) -> ToolResult:
        """在一个 execution 的指定输出流中搜索文本或正则表达式。

        选择与匹配
        ------------

        ``execution`` 的选择规则与 ``execution_status`` 相同；可选的
        ``stream`` 值与 ``read_output`` 相同。``query_mode="literal"``
        按字面文本匹配，``query_mode="regex"`` 要求 ``query`` 是有效正则，
        ``query_mode="auto"`` 先按正则解释，仅在编译失败时回退到字面匹配。

        命中上下文
        ----------

        每条命中保留原始所选流行号，并以 ``M`` 标记；前后上下文行以
        ``C`` 标记。

        Args:
            query: 要匹配的字面文本或正则表达式。
            execution: 要搜索的正整数执行编号。省略时使用当前记录，随后
                使用最近记录。
            stream: 输出流；默认 ``combined``，其余值为 ``stdout``、``stderr``、
                ``result`` 与 ``traceback``。
            query_mode: 匹配解释方式：``literal``、``regex`` 或 ``auto``；
                默认 ``auto``。
            context_before: 每个命中之前附加的相邻行数；必须大于或等于 0。
            context_after: 每个命中之后附加的相邻行数；必须大于或等于 0。
            ignore_case: 为 true 时忽略大小写。
            max_chars: 每个返回行允许显示的最大字符数；必须为正数，且只
                裁切响应文本。

        Returns:
            带 ``M`` / ``C`` 行标记的命中与上下文、匹配统计和所选流行数；
            无命中时返回零匹配结果。
        """
        return await call(
            "search_output",
            ctx,
            lambda session: session.search_output(query, execution, stream, query_mode, context_before, context_after, ignore_case, max_chars),
        )

    @mcp.tool(output_schema=None, meta=_FULL_BODY_TOOL_META)
    async def wait(
        ctx: Context, execution: int | None = None, timeout_seconds: float = DEFAULT_WAIT_SECONDS, silence_seconds: float = DEFAULT_SILENCE_SECONDS
    ) -> ToolResult:
        """等待一个 execution 结束，或两个计时器之一到点。

        两个计时器
        ----------

        与 cell 头的 ``--wait`` / ``--silence`` 相同，对应 HTTP 客户端的总超时与 read timeout：
        ``timeout_seconds`` 是这次调用最多等多久；``silence_seconds`` 是 execution 连续这么久
        没有新输出就提前返回，从这次调用开始计。默认都是 10 秒。

        到点只结束这次调用，cell 照常运行，结果写明 running 与原因，附最后几行输出；
        之后可以再调用本工具，或用 ``read_output``、``interrupt``。
        结果第一行写着它从提交到现在跑了多久；对照预期估出剩下的整数秒，例如
        ``wait(timeout_seconds=170, silence_seconds=35)``。

        选择
        ----

        ``execution`` 的选择规则与 ``execution_status`` 相同。

        完整输出交付
        ------------

        当所选 execution 的 cell 头含 ``--full-output`` 且已达到终态时，本工具
        直接返回完整 combined 正文，可以突破 8,192-token 省略；仍在运行的
        execution 继续返回 running。

        Args:
            execution: 要等待的正整数执行编号。省略时使用当前记录，随后
                使用最近记录。
            timeout_seconds: 这次调用最多等待的秒数，正数。
            silence_seconds: execution 连续这么久没有新输出就返回，正数；从这次调用开始计。

        Returns:
            选中 execution 的当前状态和可返回的输出表面。未找到记录或
            非正等待时长返回对应错误。
        """
        return await call("wait", ctx, lambda session: session.wait(execution, timeout_seconds, silence_seconds))

    @mcp.tool(output_schema=None)
    async def interrupt(ctx: Context) -> ToolResult:
        """向当前正在运行的 execution 发送 kernel 中断信号。

        中断语义
        --------

        kernel 到达 IOPub ``idle`` 后，记录才会报告 ``interrupted``、
        ``error`` 或其他最终状态。kernel 空闲时返回 idle。

        Returns:
            已发送信号时返回目标 ``execution``；kernel 空闲时返回 idle。
        """
        # On Windows an interrupt replaces the kernel process.
        return await call(
            "interrupt",
            ctx,
            lambda session: session.interrupt(),
            replaces_kernel=True,
        )

    @mcp.tool(output_schema=None)
    async def restart(ctx: Context) -> ToolResult:
        """重启 IPython kernel。

        重置边界
        --------

        若存在 running execution，它会先被终止；随后旧 kernel 停止并创建替代
        kernel。

        Returns:
            新 kernel 的状态与 PID；重启失败时返回 workspace 或 kernel
            启动错误。
        """
        return await call(
            "restart",
            ctx,
            lambda session: session.restart(),
            replaces_kernel=True,
        )

    return mcp
