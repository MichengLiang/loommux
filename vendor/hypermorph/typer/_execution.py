"""同步终端的一次资源作用域；对象操作与应用持有共用运行和退出机制。"""

from __future__ import annotations

import json
import sys
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, redirect_stdout
from functools import partial
from typing import TextIO

import anyio
import typer

from hypermorph.clients.contracts import ContractMismatchError, contract_id, require_contract
from hypermorph.clients.handle import ObjectHandle
from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor

from . import _reads, _signals
from ._diagnostics import Execution
from ._inputs import require_input_modes
from ._output import emit

type OpenObject = Callable[[typer.Context], AbstractAsyncContextManager[ObjectHandle]]
type Action = Callable[[ObjectHandle, TextIO, Execution], Awaitable[None]]


async def _using_resource[T](
    open_resource: Callable[[], AbstractAsyncContextManager[T]],
    action: Callable[[T, TextIO, Execution], Awaitable[None]],
    output: TextIO,
    execution: Execution,
) -> None:
    # 保护范围位于应用自己进入的取消作用域之外，退出任务组时不改变作用域栈的次序。
    with anyio.CancelScope() as cleanup:
        async with open_resource() as resource:
            try:
                await action(resource, output, execution)
            except BaseException as error:
                execution.remember(error)
                raise
            else:
                execution.stage = "cleanup"
            finally:
                # 停止当前工作以后仍要等待应用退出；接收器此时继续记录信号，不能把清理截断。
                cleanup.shield = True


async def _using_object(
    expected: ObjectDescriptor,
    open_object: OpenObject,
    context: typer.Context,
    action: Action,
    output: TextIO,
    execution: Execution,
) -> None:
    async def checked(handle: ObjectHandle, output: TextIO, execution: Execution) -> None:
        execution.stage = "contract"
        require_contract(expected, handle.descriptor)
        require_input_modes(expected, handle.descriptor)
        await action(handle, output, execution)

    await _using_resource(partial(open_object, context), checked, output, execution)


async def _invoke(command: CommandDescriptor, values: Mapping[str, object], handle: ObjectHandle, output: TextIO, execution: Execution) -> None:
    execution.calling()
    try:
        value = await handle.invoke_named(command.name, values)
    except BaseException as error:
        execution.refused(error)
        raise
    execution.succeeded()
    emit({"value": value}, output, execution)


def outcome(operation: Callable[[TextIO, Execution], Awaitable[None]], execution: Execution) -> int:
    """运行一次终端执行，失败时把诊断写到 stderr，交回退出码（成功是 0）。"""
    output = sys.stdout
    try:
        # 应用/领域的 print 是诊断，业务回答只经保存的输出流交一行 JSON。
        with redirect_stdout(sys.stderr):
            failure = _signals.run(partial(operation, output, execution), execution)
    except (Exception, BaseExceptionGroup) as error:
        failure = error
    if failure is None and execution.interrupted is None:
        return 0
    if failure is not None and execution.interrupted is None and not isinstance(failure, (Exception, BaseExceptionGroup)):
        raise failure
    diagnostic, code = execution.failed(failure)
    sys.stderr.write(json.dumps(diagnostic, ensure_ascii=False) + "\n")
    sys.stderr.flush()
    return code


def _run(operation: Callable[[TextIO, Execution], Awaitable[None]], execution: Execution) -> None:
    code = outcome(operation, execution)
    if code:
        raise typer.Exit(code)


def run_command(expected: ObjectDescriptor, command: CommandDescriptor, open_object: OpenObject, context: typer.Context, values: Mapping[str, object]) -> None:
    _run(partial(_using_object, expected, open_object, context, partial(_invoke, command, values)), Execution())


def run_snapshot(expected: ObjectDescriptor, open_object: OpenObject, context: typer.Context) -> None:
    _run(partial(_using_object, expected, open_object, context, _reads.snapshot), Execution(executed=None, committed=None))


def run_watch(expected: ObjectDescriptor, open_object: OpenObject, context: typer.Context, timeout: float | None) -> None:
    _run(partial(_using_object, expected, open_object, context, partial(_reads.watch, timeout)), Execution(executed=None, committed=None))


def watch_by_contract(contract: str, open_object: Callable[[], AbstractAsyncContextManager[ObjectHandle]], timeout: float | None) -> int:
    """一次性终端投影的 ``watch``：手里只有生成物记下的契约标识，没有描述；观察、信号与诊断与上面的 ``watch`` 同一份。

    :returns: 退出码（docs/reference/typer.rst 的“退出结果”）。
    """

    async def checked(handle: ObjectHandle, output: TextIO, execution: Execution) -> None:
        execution.stage = "contract"
        # watch 没有参数，只核对契约；线上描述算出的标识与生成时记下的相同，才说明这份生成物还对这个对象。
        if contract_id(handle.descriptor) != contract:
            raise ContractMismatchError(f"{handle.descriptor.object_id!r} does not match the generated projection")
        await _reads.watch(timeout, handle, output, execution)

    return outcome(partial(_using_resource, open_object, checked), Execution(executed=None, committed=None))
