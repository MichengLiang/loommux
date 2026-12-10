"""CLI 的本次命令事实与原始异常分开保存；HTTP 信封不能表达未知事实。"""

from __future__ import annotations

import signal
from dataclasses import dataclass

import typer

from hypermorph.clients.contracts import ContractMismatchError
from hypermorph.clients.errors import RemoteCommandError, error_identifier
from hypermorph.objects.public_values import PublicValueError
from hypermorph.runtime import CommandArgumentsError, RuntimeBoundaryError


def leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [item for nested in error.exceptions for item in leaves(nested)]
    return [error]


def original(error: BaseException) -> dict[str, object]:
    return {
        "identifier": error.identifier if isinstance(error, RemoteCommandError) else error_identifier(type(error)),
        "message": str(error),
        "phase": getattr(error, "phase", None),
        "executed": getattr(error, "executed", None),
        "committed": getattr(error, "committed", None),
    }


def _call_facts(error: BaseException) -> tuple[str | None, bool | None, bool | None]:
    if hasattr(error, "executed") or hasattr(error, "committed"):
        return getattr(error, "phase", None), getattr(error, "executed", None), getattr(error, "committed", None)
    if isinstance(error, RuntimeBoundaryError):
        return "admission", False, False
    if isinstance(error, ConnectionError) or not isinstance(error, Exception):
        return None, None, None
    return "execution", True, False


def _input_error(error: BaseException) -> bool:
    return isinstance(error, CommandArgumentsError) or (isinstance(error, (PublicValueError, RemoteCommandError)) and error.phase == "input")


def _exit_code(stage: str, items: list[BaseException]) -> int:
    if stage == "configuration":
        return 2
    if stage == "call" and all(_input_error(item) for item in items):
        return 2
    return 1


def _factory_stage(error: BaseException | None) -> str:
    if isinstance(error, ContractMismatchError):
        return "contract"
    if isinstance(error, typer.BadParameter):
        return "configuration"
    return "connection"


@dataclass
class Execution:
    """只保存这次调用的证据，读取及工厂异常的同名属性不自动成为命令事实。

    工厂创建与进入采用同一边界：只有直接交付的 BadParameter 明确表示配置输入错误。
    ValueError/TypeError 也包括 SDK 契约、描述交付及清理失败，不能据此推断配置来源。
    进入期的组合错误不被拆成“全是输入错误”，否则会吞掉清理失败的退出结果。
    """

    stage: str = "connection"
    phase: str | None = None
    executed: bool | None = False
    committed: bool | None = False
    primary: BaseException | None = None
    interrupted: int | None = None

    def interrupt(self, number: int) -> None:
        # 第一个已接收的停止信号决定退出码；重复请求不能抹去它或中断已屏蔽的资源退出。
        if self.interrupted is None:
            self.interrupted = number

    def remember(self, error: BaseException) -> None:
        if self.primary is None:
            self.primary = error

    def calling(self) -> None:
        self.stage = "call"
        self.executed = self.committed = None

    def refused(self, error: BaseException) -> None:
        items = leaves(error)
        # SDK 已交付的事实比附带的取消或裸清理异常更具体，不能因此丢掉已知提交。
        known = [item for item in items if hasattr(item, "executed") or hasattr(item, "committed")]
        facts = {_call_facts(item) for item in known or items}
        self.phase, self.executed, self.committed = facts.pop() if len(facts) == 1 else (None, None, None)

    def succeeded(self) -> None:
        self.phase, self.executed, self.committed = None, True, True

    def failed(self, error: BaseException | None) -> tuple[dict[str, object], int]:
        items = [] if error is None else leaves(error)
        if self.primary is not None:
            extra = [item for item in items if all(item is not previous for previous in leaves(self.primary))]
            if extra:
                self.stage = "cleanup"
                items = [*leaves(self.primary), *extra]
        elif self.stage == "connection":
            self.stage = _factory_stage(error)
        causes = [original(item) for item in items]
        if self.interrupted is not None:
            name = signal.Signals(self.interrupted).name
            received = {"identifier": f"signal.{name}", "message": f"received {name}", "phase": None, "executed": None, "committed": None}
            return {
                **received,
                "stage": "signal",
                "phase": self.phase,
                "executed": self.executed,
                "committed": self.committed,
                "causes": [received, *causes],
            }, 128 + self.interrupted
        assert error is not None
        return {
            "stage": self.stage,
            "identifier": original(error)["identifier"],
            "message": str(error),
            "phase": self.phase,
            "executed": self.executed,
            "committed": self.committed,
            "causes": causes,
        }, _exit_code(self.stage, items)
