"""客户端错误保留公共含义与执行事实，传输诊断附在判断所需的位置。"""

from __future__ import annotations

from collections.abc import Mapping


class RemoteCommandError(Exception):
    """未共享应用异常类型时交付的远端错误。

    identifier 定位公开异常，arguments 与 data 保存结构化内容。
    phase、executed 和 committed 区分接纳、执行、结果交付与未知结果；
    diagnostics 保存请求信息，业务判断依赖前面的公共事实。

    回溯只印类名与消息，类名是 SDK 的；建成时带一条注记（PEP 678），写出 identifier 与 data 里的字段名，读的人在回溯里
    就知道它是哪一种远端错误、字段在哪里。消息不动：MCP 与终端各自把它与 identifier 分开交出
    （:ref:`错误与取消：执行、等待和结果各有归属`）。
    """

    def __init__(
        self,
        identifier: str,
        message: str,
        *,
        arguments: tuple[object, ...] = (),
        data: Mapping[str, object] | None = None,
        phase: str = "execution",
        executed: bool | None = True,
        committed: bool | None = False,
        diagnostics: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.identifier = identifier
        self.arguments = arguments
        self.data = dict(data or {})
        self.phase, self.executed, self.committed = phase, executed, committed
        self.diagnostics = dict(diagnostics or {})
        # 服务端的异常若带着注记，vars(error) 里有 __notes__，随 data 过线；它不是领域的字段。
        names = [name for name in self.data if not (name.startswith("__") and name.endswith("__"))]
        fields = f"; fields in .data: {', '.join(names)}" if names else ""
        self.add_note(f"remote error {identifier}{fields}")


class ConnectionFailedError(ConnectionError):
    """没拿到回答，这次请求也没有改变什么：连不上（请求没交给服务端），或读请求的连接在回答到达之前断了。

    读请求（描述、快照、建立观察、取回内容）不改变状态，服务端收没收到都一样；断在回答之前时已经换一条连接重试过一次。
    命令断在回答之前是 :class:`CommandResultUnknownError`。
    """

    executed = False
    committed = False


class CommandResultUnknownError(ConnectionError):
    """请求可能已经执行，连接或响应无法交付确定结果；SDK 不重复命令。"""

    executed = None
    committed = None


class ObservationLostError(ConnectionError):
    """观察的连接在对象结束之前断了：流结束时没有收到 ``closed``，或读到一半传输失败。

    对象与 Runtime 可能都还在——例如服务端局部停止了它的传输；再次观察从完整
    Snapshot 开始。对象真的关了时，观察以 ``closed`` 正常结束，不交付这个错误。
    """


def error_identifier(error_type: type[BaseException]) -> str:
    """公开异常保留模块和限定名，恢复仅使用应用显式提供的类型。"""

    return f"{error_type.__module__}.{error_type.__qualname__}"


def restore_error(error: RemoteCommandError, public_errors: tuple[type[Exception], ...]) -> Exception:
    """按共享契约还原服务端抛出的那一个异常，绝不按网络字符串导入任意 Python 类型。

    信封带着异常的全部状态（``args`` 与实例属性），所以用类型的 ``__new__`` 建出实例、放回这两样，不调构造器：
    构造器的参数不是 ``args``（消息交给 ``super().__init__``、字段写成属性）时重调会崩，构造器自己拼消息的重调会
    把消息拼两遍（:ref:`错误与取消：执行、等待和结果各有归属`）。
    """

    for error_type in public_errors:
        if error_identifier(error_type) == error.identifier:
            restored = error_type.__new__(error_type, *error.arguments)
            restored.args = tuple(error.arguments)
            vars(restored).update(error.data)
            # 公共事实跟随原异常类型，HTTP 诊断仍保留在异常链的远端信封中。
            vars(restored).update(phase=error.phase, executed=error.executed, committed=error.committed)
            restored.__cause__ = error
            return restored
    return error
