"""对象句柄从描述建立控制面，观察会话提供状态视图。

动态句柄从服务端描述反射命令；以 ``domain=`` 声明领域类的子类是具体句柄，
它的 Python 声明就是契约（见 :ref:`具体句柄就是契约`）。

值的形状由句柄手里有没有领域类型决定，不由传输决定（见 :ref:`值的形状`）：具体
句柄在哪里都交付领域类型，跨进程时按自己的声明解码；动态句柄按描述里的类型交付，同进程
的描述带着真实类型，跨进程的只剩类型名，值保持线上形状。
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping
from functools import cache
from inspect import Parameter, Signature
from types import get_original_bases
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    cast,
    get_args,
    get_origin,
    get_type_hints,
)

from hypermorph.commands import Command, CommandResult
from hypermorph.objects.descriptors import (
    CommandDescriptor,
    FieldDescriptor,
    ObjectDescriptor,
    ParameterDescriptor,
)
from hypermorph.objects.fields import UNSET, UpdateMode
from hypermorph.objects.help import Shown, command_help, dynamic_handle_help, returned_annotation
from hypermorph.objects.live import LiveObject
from hypermorph.objects.public_values import PublicValueError
from hypermorph.state import ObservationFrame, Snapshot, apply_frame

from .errors import RemoteCommandError, restore_error
from .observation import ObservationSession

if TYPE_CHECKING:
    from .client import PythonClient


class ObjectHandle[State: Mapping[str, object] = dict[str, object]]:
    """一个已打开对象的 Python 形状句柄。

    直接使用时是动态句柄，命令从描述反射；子类以 ``domain=`` 声明领域类，成为
    具体句柄，声明本身就是契约（见 :ref:`具体句柄就是契约`）。
    """

    _domain: ClassVar[type[LiveObject] | None] = None
    _public_errors: ClassVar[tuple[type[Exception], ...]] = ()

    def __init_subclass__(cls, *, domain: type[LiveObject] | None = None, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if domain is not None:
            cls._domain = domain

    def __init__(self, client: PythonClient, descriptor: ObjectDescriptor) -> None:
        """绑定客户端和对象描述。

        :param client: 负责发送命令和观察请求的 PythonClient。
        :param descriptor: 由服务端或本地 Runtime 提供的对象描述。
        """

        self._client = client
        self._descriptor = descriptor
        self._commands = {command.name: command for command in descriptor.commands}
        self._methods: dict[str, Callable[..., Awaitable[object]]] = {}
        if type(self) is ObjectHandle:
            # pydoc 与 IPython 的 ? 遇到实例自己带一份与类不同的说明时读它；动态句柄的类说明不知道它连着哪个对象。生成句柄与
            # 应用的子类不挂：它们的类说明就是对象的 help，pydoc 照类写时还列出真实的方法。
            self.__doc__ = dynamic_handle_help(descriptor, frozenset(name for name in dir(ObjectHandle) if not name.startswith("_")))

    @classmethod
    def __contract__(cls) -> ObjectDescriptor:
        """这个具体句柄声明的契约；核对的一方（``client.get`` 与 Runtime 的 ``as_type``）只问它要这份描述。

        :raises TypeError: 句柄没有以 ``domain=`` 声明领域类。
        """

        return handle_descriptor(cls)

    def __repr__(self) -> str:
        # pydoc 的 help 与 IPython 的 String form 都从 repr 起头；写出身份与类名，没有类说明的对象也认得出是谁。
        return f"<{type(self).__name__} {self._descriptor.object_id!r}：{self._descriptor.qualname}>"

    @property
    def descriptor(self) -> ObjectDescriptor:
        """服务端或本地 Runtime 交来的对象描述。"""

        return self._descriptor

    async def snapshot(self) -> Snapshot[State]:
        """读取此句柄所代表对象的完整当前状态。

        :returns: 最近一次已提交的 Snapshot。
        """

        self._client._ensure_open()
        snapshot = await self._client._transport.snapshot(self._object_id)
        return self._project_state(snapshot)

    def _project_state(self, snapshot: Snapshot) -> Snapshot[State]:
        if (contract := self._decoding_contract()) is not None:
            from hypermorph.protocol.values import decode_snapshot

            snapshot = decode_snapshot(snapshot, contract)
        return cast(Snapshot[State], snapshot)

    def _decoding_contract(self) -> ObjectDescriptor | None:
        """需要解码时的契约：具体句柄经 JSON 传输时，值要按它的声明恢复成领域类型。

        本地传输交来的本来就是领域值；动态句柄没有领域类型可以恢复。
        """

        if self._domain is None or self._client._transport.value_format != "json":
            return None
        return handle_descriptor(type(self))

    async def invoke(
        self,
        name: str,
        /,
        *args: object,
        **kwargs: object,
    ) -> CommandResult:
        """调用反射出的命令，并避开句柄辅助方法的名称冲突。

        Python 类可以合法定义 ``observe`` 或 ``descriptor`` 等方法，而这些名称
        同时属于句柄的便利 API。显式 ``invoke`` 通过命令名访问这些入口。
        接收者和命令选择是位置专用参数，业务关键字 self/name 因而继续传到领域方法。

        :param name: 公开命令名。
        :param args: 位置参数。
        :param kwargs: 关键字参数。
        :returns: 已提交命令结果：业务值、这次提交的整份状态与更新。具体句柄经 JSON 传输时三者都按声明
            解码，成本随状态大小增长，与 :meth:`snapshot` 相同；只要业务值时调用命令方法。
        :raises AttributeError: 命令不在对象描述中时抛出。
        """

        __tracebackhide__ = True
        result = await self._submit(name, lambda: self._client._transport.invoke(Command(self._object_id, name, args, kwargs, self._client._caller)))
        if (contract := self._decoding_contract()) is not None:
            from hypermorph.protocol.values import decode_result

            result = decode_result(result, contract, name)
        return result

    async def invoke_value(self, name: str, /, *args: object, **kwargs: object) -> object:
        """按名字调用，只交业务值；参数保持普通 Python 的位置与关键字形式。

        传输只取回业务值（跨进程时 Snapshot 与更新不过线）；完整的提交由 :meth:`invoke` 交付。
        接收者与命令名位置专用，业务关键字原样转发。
        """

        __tracebackhide__ = True
        value = await self._submit(name, lambda: self._client._transport.invoke_value(Command(self._object_id, name, args, kwargs, self._client._caller)))
        return self._return_value(name, value)

    async def invoke_named(self, name: str, values: Mapping[str, object], /) -> object:
        """按参数名给值，只交业务值；省略保留到拥有真实描述的一侧排位。

        线上描述里的默认值可能只是展示文本，不能在句柄处补位置空位。
        映射中的 self、name、values、caller 都是业务参数，不与接合参数绑定。
        """

        __tracebackhide__ = True
        value = await self._submit(name, lambda: self._client._transport.invoke_named(self._object_id, name, values, caller=self._client._caller))
        return self._return_value(name, value)

    def _return_value(self, name: str, value: object) -> object:
        if (contract := self._decoding_contract()) is None:
            return value
        from hypermorph.protocol.values import decode_return

        return decode_return(value, contract, name)

    async def _submit[T](
        self,
        name: str,
        send: Callable[[], Awaitable[T]],
    ) -> T:
        """在共同的生命周期与命令检查后运行传输委托，恢复公开错误；结果保持传输形状。

        从服务端回答里恢复出来的错误（远端信封本身，或 ``__cause__`` 是远端信封的）在这里带着新的调用栈抛出：失败发生在
        服务端，传输那一串帧说的是回答怎样送回来，诊断已经在信封上（:ref:`错误与取消：执行、等待和结果各有归属`）。
        同进程时没有信封：领域抛出的从领域的第一帧重新起头，预料之中的拒绝从这里起，其余（传输失败、缺陷）一帧不动。
        句柄这几帧标着 ``__tracebackhide__``，IPython 与 pytest 跳过它们；IPython 照印抛出的那一帧（最后一帧）。
        """

        __tracebackhide__ = True
        self._client._ensure_open()
        if name not in self._commands:
            raise AttributeError(name)
        try:
            return await send()
        except RemoteCommandError as error:
            restored = restore_error(error, self._public_errors)
            error.__traceback__ = None
            if restored is error:
                raise error
            raise restored from error
        except Exception as error:
            if not isinstance(envelope := error.__cause__, RemoteCommandError):
                # 写在这里：只用远程对象的人导入客户端时，不为 Runtime 付导入（tests/imports/test_entries.py）。
                from hypermorph.runtime.lifecycle import RuntimeBoundaryError
                from hypermorph.runtime.object import domain_traceback

                domain = domain_traceback(error.__traceback__)
                refused = isinstance(error, (RuntimeBoundaryError, PublicValueError)) and not error.defect
                if domain is None and not refused:
                    raise
                # 抛的是同一个异常，不是处理途中的新错；写 from 会盖住领域自己的异常链。
                raise error.with_traceback(domain)  # noqa: B904
            # SDK 自己的公开错误（参数不对、对象不在……）在传输里就从回答恢复好了，信封挂在 __cause__ 上。
            envelope.__traceback__ = None
            raise error.with_traceback(None) from envelope

    def observe(self) -> ObservationSession[Snapshot[State]]:
        """建立完整状态观察；进入上下文取得首帧，离开立即释放资源。

        会话将单次更新或远程追赶更新物化为完整状态。收到 Snapshot 时整份替换基线。
        观察会话由客户端持有，客户端关闭也会结束尚未退出的会话。
        具体句柄先按操作解码每一帧，再折叠到已解码的状态上，与 ``observe_frames()``
        的读者用同一种方法：一帧的成本跟着改动走，不必每帧整份解码。
        """

        decode = self._frame_decoding()
        current: Snapshot | None = None

        def materialize(frame: ObservationFrame) -> Snapshot[State]:
            nonlocal current
            current = apply_frame(current, decode(frame))
            return cast(Snapshot[State], current)

        return self._client._make_observation(self._object_id, materialize)

    def observe_frames(self) -> ObservationSession[ObservationFrame]:
        """建立原始 Snapshot/StateUpdate 观察，具有相同的资源与取消合同。

        具体句柄的帧与 ``snapshot()``、``invoke()`` 交付同一种形状：基线整份解码，更新按
        操作解码。
        """

        return self._client._make_observation(self._object_id, self._frame_decoding())

    def _frame_decoding(self) -> Callable[[ObservationFrame], ObservationFrame]:
        """一条观察的逐帧解码；不需要解码时帧原样就是交付的形状。"""

        if (contract := self._decoding_contract()) is None:
            return lambda frame: frame
        from hypermorph.protocol.values import frame_decoder

        return frame_decoder(contract)

    def __dir__(self) -> list[str]:
        """公开定义参与 Python 属性发现，交互环境据此邀请下一次调用。"""

        return sorted(set(super().__dir__()) | self._commands.keys())

    def __getattr__(self, name: str) -> Callable[..., Awaitable[object]]:
        """投影领域返回值、真实签名与完整说明，辅助入口仍保留完整提交。"""

        if name.startswith("_") or name not in self._commands:
            raise AttributeError(name)
        if name in self._methods:
            return self._methods[name]

        async def invoke(*args: object, **kwargs: object) -> object:
            __tracebackhide__ = True
            return await self.invoke_value(name, *args, **kwargs)

        command = self._commands[name]
        returned = returned_annotation(command, self.descriptor.schema_definitions)
        invoke.__name__ = name
        invoke.__qualname__ = f"{self.descriptor.qualname}.{name}"
        invoke.__doc__ = command_help(command, self.descriptor.schema_definitions)
        invoke.__annotations__ = {
            **{parameter.name: parameter.type_hint for parameter in command.parameters},
            "return": returned.text if isinstance(returned, Shown) else returned,
        }
        # 委托仍接受通用参数，供 Runtime 统一报告绑定错误；内省取得领域签名，
        # 因而补全、help 和实际执行共享同一份参数事实。
        invoke.__dict__["__signature__"] = Signature(
            [
                Parameter(
                    parameter.name,
                    getattr(Parameter, parameter.kind.upper()),
                    default=Parameter.empty if parameter.default is UNSET else parameter.default,
                    annotation=parameter.type_hint,
                )
                for parameter in command.parameters
            ],
            return_annotation=returned,
        )
        self._methods[name] = invoke
        return invoke

    @property
    def _object_id(self) -> str:
        """返回所有传输操作都需要的稳定对象身份。"""

        object_id = self.descriptor.object_id
        if object_id is None:
            raise RuntimeError("a client handle requires a descriptor object_id")
        return object_id


@cache
def handle_descriptor(handle: type[ObjectHandle[Any]]) -> ObjectDescriptor:
    """读回具体句柄声明的契约（见 :ref:`具体句柄就是契约`）。

    只含比较与解码需要的事实：领域类的模块与限定名、公开错误、字段类型与更新
    模式、命令的参数与返回类型。说明、schema 与守卫来自服务端描述。

    应用可以继承具体句柄，添加自己的组合方法。契约属于以 ``domain=`` 声明的那个
    类，从它读取；子类添加的方法不是领域命令，不进入契约。

    :raises TypeError: 句柄没有以 ``domain=`` 声明领域类。
    """

    domain = handle._domain
    if domain is None:
        raise TypeError(f"{handle.__qualname__} is not a concrete handle: declare domain=")
    # __init_subclass__ 只在给出 domain= 的类上写 _domain，MRO 里第一个自己持有它的类就是声明者。
    declared = next(cls for cls in handle.__mro__ if "_domain" in vars(cls))
    state = next(get_args(base)[0] for base in get_original_bases(declared) if get_origin(base) is ObjectHandle)
    return ObjectDescriptor(
        object_id=None,
        name=domain.__name__,
        qualname=domain.__qualname__,
        module=domain.__module__,
        fields=_declared_fields(state),
        commands=_declared_commands(declared),
        errors=tuple(f"{error.__module__}.{error.__qualname__}" for error in handle._public_errors),
    )


def _declared_fields(state: type) -> tuple[FieldDescriptor, ...]:
    """``State`` 的注解；更新模式写在 ``Annotated`` 里，与领域类的写法相同。"""

    fields = []
    for name, hint in get_type_hints(state, include_extras=True).items():
        update_mode = "replace"
        if get_origin(hint) is Annotated:
            hint, *metadata = get_args(hint)
            update_mode = next((m.value for m in metadata if isinstance(m, UpdateMode)), "replace")
        fields.append(FieldDescriptor(name=name, type_hint=hint, update_mode=update_mode))
    return tuple(fields)


def _declared_commands(declared: type) -> tuple[CommandDescriptor, ...]:
    """声明者的公开异步方法就是领域命令。"""

    commands = []
    for name, method in vars(declared).items():
        if name.startswith("_") or not inspect.iscoroutinefunction(method):
            continue
        method_signature = inspect.signature(method, eval_str=True)
        # 首个参数是句柄自身，位置专用，使领域参数可以叫 self。
        _, *parameters = method_signature.parameters.values()
        commands.append(
            CommandDescriptor(
                name=name,
                parameters=tuple(
                    ParameterDescriptor(
                        name=parameter.name,
                        type_hint=parameter.annotation,
                        kind=parameter.kind.name.lower(),
                        default=UNSET if parameter.default is Parameter.empty else parameter.default,
                    )
                    for parameter in parameters
                ),
                return_type=method_signature.return_annotation,
            )
        )
    return tuple(commands)
