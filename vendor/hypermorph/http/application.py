"""对象 HTTP 路由把外部请求转换为命令，提交与状态仍由 Runtime 拥有。

以 500 回答的失败同时写进 ``hypermorph.http.application`` 的日志，带调用栈。500 意味着缺陷：
领域没有声明过这种失败，交付的值不符合注解，或 Runtime 被误用。这些失败只回给调用方的话，
服务端看不到，而调用方可能是已经关掉的页面或不看响应的脚本。领域声明过的错误（422）、
请求本身的错误（4xx）与关闭中的拒绝（503）是预期的回答，不写日志。
"""

import logging
import secrets
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from json import JSONDecodeError, dumps, loads
from pathlib import Path
from typing import Annotated, cast

import anyio
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from hypermorph.clients.errors import error_identifier
from hypermorph.commands import Command, CommandResult
from hypermorph.content import ContentStore
from hypermorph.envelopes import error_payload
from hypermorph.objects.descriptors import ObjectDescriptor, ObjectLife
from hypermorph.objects.public_values import PublicValueError, explained, wire_json
from hypermorph.protocol.codec import (
    descriptor_to_dict,
    value_payload,
)
from hypermorph.protocol.frames import frame_bytes
from hypermorph.protocol.long_poll import WAIT_DEFAULT_SECONDS, WAIT_LIMIT_SECONDS
from hypermorph.protocol.models import (
    CommandMessage,
    DescriptorMessage,
    ResultMessage,
    SnapshotMessage,
    ValueMessage,
    WatchDeclared,
    WatchedObjects,
)
from hypermorph.runtime import (
    CommandArgumentsError,
    CommandNotFoundError,
    CommandUnavailableError,
    ObjectItem,
    ObjectNotFoundError,
    ObjectWatch,
    Runtime,
    RuntimeBoundaryError,
    RuntimeClosedError,
    WatchEnd,
)
from hypermorph.runtime.arguments import command_arguments
from hypermorph.state import ObservationFrame, Snapshot, apply_frame

from .content import mount_content
from .openapi import COMMAND_BODY, PROTOCOL, WATCH_BODY, error_responses, live_openapi
from .sse import Observation, directory_event_value, event_value, open_observation, watch_event_value

logger = logging.getLogger(__name__)

# 浏览器一端的状态协议（javascript/state 的 esbuild 产物）随 wheel 放在包里。它和检查器一样属于协议这一侧，
# 由协议应用同源交出：用公开 API 建起来的应用，都能从参考文档说的 /protocol/state.js 导入。
PROTOCOL_ASSETS = Path(__file__).resolve().parents[1] / "assets"
# 检查器的页面工程住在 workbench 下（Workbench.serve() 是它最早的宿主），构建结果随 wheel 分发。
# 这里只引用路径、不导入 workbench：协议应用不依赖工作台。
INSPECTOR = Path(__file__).resolve().parents[1] / "workbench" / "inspector" / "browser"


def _boundary_status(error: RuntimeBoundaryError) -> int:
    """边界错误的状态码：缺陷一律 500，预料之中的拒绝照种类分。"""

    if error.defect:
        return 500
    if isinstance(error, RuntimeClosedError):
        return 503
    if isinstance(error, (ObjectNotFoundError, CommandNotFoundError)):
        return 404
    if isinstance(error, CommandUnavailableError):
        # 请求本身成立，与对象此刻的状态冲突；状态改变以后同一请求可以成功。
        return 409
    return 400


def _note_defect(defect: bool, error: BaseException, where: str) -> None:
    if defect:
        logger.error("%s failed with an undeclared %s: %s", where, type(error).__name__, error, exc_info=error)


def _where(request: Request) -> str:
    # 命令路由解析出对象与命令后记在请求上；交给异常处理器的失败据此说出是哪条命令。
    return getattr(request.state, "command", f"{request.method} {request.url.path}")


# 协议入口是生成的客户端用的，/docs 里归在一组。
_PROTOCOL: list[str | Enum] = [PROTOCOL]

_COMMAND_ERRORS = error_responses(400, 404, 409, 422, 500, 503)


def create_app(runtime: Runtime, *, inspector: bool = False, contents: ContentStore | None = None) -> FastAPI:
    """为已经打开对象的 Runtime 创建薄 HTTP 应用。

    应用同源给出 ``/protocol/state.js``（浏览器一端的状态协议，见 :doc:`/reference/javascript-state`）。
    ``inspector`` 为真时，``/`` 另给出检查器页面：列出 Runtime 里的对象，以描述生成的面板观察、操作它们。

    整个应用可以挂在宿主的任何路径下：检查器以相对路径引用旁边的资源，并从脚本所在的目录推出协议地址，
    根路径可以留给宿主。挂在子路径（Starlette 的 ``Mount("/console", ...)``）时，不带结尾斜线的
    ``/console`` 要由宿主路由补成 ``/console/``（Starlette 路由的 ``redirect_slashes`` 默认如此），
    相对资源才解析到挂载点之下。

    :param runtime: 持有公共对象、命令和观察流的 Runtime。
    :param inspector: 是否在 ``/`` 给出检查器页面。
    :param contents: 内容仓；给了就挂上 ``POST /content`` 与 ``GET /content/{sha256}``（见 :ref:`二进制的值：大的挪到行外`），
        没有要传的二进制就不给。内容仓的打开与关闭归给出它的一方。
    :returns: 提供对象描述、Snapshot、命令、SSE 观察端点与 ``/protocol`` 的 FastAPI 应用。
    """

    # /docs 加一个按名字过滤的框：一座楼里可能开着很多对象，每个对象一组。
    app = FastAPI(title="Hypermorph", swagger_ui_parameters={"filter": True})
    app.openapi = live_openapi(app, runtime)

    @app.exception_handler(RuntimeBoundaryError)
    async def boundary(request: Request, error: RuntimeBoundaryError) -> JSONResponse:
        _note_defect(error.defect, error, _where(request))
        return JSONResponse(
            status_code=_boundary_status(error),
            content=error_payload(error, phase="admission"),
        )

    @app.exception_handler(PublicValueError)
    async def value_error(request: Request, error: PublicValueError) -> JSONResponse:
        # 输入不合注解是调用方的错；别的阶段是领域交出的值不合它自己的声明。
        defect = error.phase != "input"
        _note_defect(defect, error, _where(request))
        return JSONResponse(
            status_code=500 if defect else 400,
            content=error_payload(error, phase=error.phase, committed=error.committed),
        )

    @app.get("/objects", summary="列出全部对象的描述", tags=_PROTOCOL, responses={200: {"model": list[DescriptorMessage]}, **error_responses(503)})
    async def objects() -> list[dict[str, object]]:
        """返回所有已打开对象的公开描述。"""

        return [descriptor_to_dict(item) for item in runtime.objects()]

    @app.get("/object/descriptor", summary="一个对象的描述", tags=_PROTOCOL, responses={200: {"model": DescriptorMessage}, **error_responses(404, 503)})
    async def describe(object_id: str) -> dict[str, object]:
        """返回一个对象的公开描述。

        :param object_id: Runtime 对象身份。
        :returns: 可 JSON 化的对象描述。
        :raises ObjectNotFoundError: 这个身份没有打开的对象（404）。
        :raises RuntimeClosedError: Runtime 已经关闭（503）。
        """

        return descriptor_to_dict(runtime.describe(object_id))

    @app.get("/object/snapshot", summary="一个对象的 Snapshot", tags=_PROTOCOL, responses={200: {"model": SnapshotMessage}, **error_responses(404, 503)})
    async def snapshot(object_id: str) -> Response:
        """返回一个对象最近提交的完整 Snapshot。

        :param object_id: Runtime 对象身份。
        :returns: 完整 Snapshot 的 JSON 响应，与观察流共用同一帧的编码缓存。
        :raises ObjectNotFoundError: 这个身份没有打开的对象（404）。
        :raises RuntimeClosedError: Runtime 已经关闭（503）。
        """

        return await _snapshot_response(runtime, object_id)

    @app.post(
        "/commands",
        summary="提交命令，交回业务值",
        response_model=None,
        tags=_PROTOCOL,
        # 处理函数自己读请求体（_json_object）：不合格的一律以 CommandArgumentsError 走 400，422 只留给领域声明过的
        # 错误；让 FastAPI 校验，根不是对象的请求体会先被它以自己的 422 拒绝。所以请求体的 schema 只写进文档。
        openapi_extra=COMMAND_BODY,
        responses={200: {"model": ValueMessage}, **_COMMAND_ERRORS},
    )
    async def invoke(request: Request) -> Response:
        """读取 JSON 中的对象身份、命令名和参数，提交公开命令，只交回业务值。

        调用命令方法的人只要业务值；Runtime 照旧产生完整提交，跨进程时只把要的那一部分送过线。
        要这次提交的完整 Snapshot 与 StateUpdate，用 ``POST /commands/result``。

        请求体是 ``CommandMessage``：object_id/name 字符串、args 列表、kwargs mapping 与可选的 caller。

        :returns: ``{"value": 方法返回值}``。
        :raises CommandArgumentsError: 请求体不是 JSON 对象或信封不合格（400）；对象、命令与生命周期边界的拒绝另有状态码。
        """

        return await _command_response(runtime, _json_object(await request.body()), request, _value_response)

    @app.post(
        "/commands/result",
        summary="提交命令，交回完整提交",
        response_model=None,
        tags=_PROTOCOL,
        openapi_extra=COMMAND_BODY,
        responses={200: {"model": ResultMessage}, **_COMMAND_ERRORS},
    )
    async def invoke_result(request: Request) -> Response:
        """与 ``POST /commands`` 同一份请求与错误，交回完整提交。

        :returns: 方法返回值、这次提交的完整 Snapshot 和 StateUpdate。
        :raises CommandArgumentsError: 请求体不是 JSON 对象或信封不合格（400）；对象、命令与生命周期边界的拒绝另有状态码。
        """

        return await _command_response(runtime, _json_object(await request.body()), request, _result_response)

    _mount_observation(app, runtime)
    _mount_directory(app, runtime)
    _mount_object_routes(app, runtime)
    if contents is not None:
        mount_content(app, contents)
    app.mount("/protocol", StaticFiles(directory=PROTOCOL_ASSETS), name="state-protocol")
    if inspector:
        # 页面兜底挂在最后：路由按登记顺序匹配，/objects、/protocol 这些名字仍归协议；
        # 协议里没有的路径由 StaticFiles 回答（404，非 GET 为 405）。
        app.mount("/", StaticFiles(directory=INSPECTOR, html=True), name="inspector")
    return app


def _json_response(payload: object) -> Response:
    """把载荷一遍编成 JSON 字节交出。

    路由返回 dict 时，FastAPI 先用 ``jsonable_encoder`` 把它整份走一遍、再 ``json.dumps``：状态有多大，
    这两遍就有多重，而载荷里的领域值只需要编码一次。
    """

    return Response(wire_json(payload), media_type="application/json")


def _value_response(result: CommandResult) -> Response:
    return _json_response(value_payload(result))


async def _snapshot_response(runtime: Runtime, object_id: str) -> Response:
    # 协议的 /object/snapshot 与给裸 HTTP 的 /objects/{id}/snapshot 是同一份回答：与观察流共用同一帧的编码缓存。
    return Response(content=frame_bytes(await runtime.snapshot(object_id)), media_type="application/json")


def _result_response(result: CommandResult) -> Response:
    # 快照和更新像观察流一样以帧为根编码，再拼入信封；序列化的深度不包含外层信封。
    # 这样也能复用已编码的帧，不必先为公开载荷复制两份帧数据。
    head = wire_json({"object_id": result.object_id, "value": result.value})
    body = b"".join((head[:-1], b',"snapshot":', frame_bytes(result.snapshot), b',"update":', frame_bytes(result.update), b"}"))
    return Response(content=body, media_type="application/json")


def _mount_directory(app: FastAPI, runtime: Runtime) -> None:
    """目录的观察端点：与对象的观察一样，在返回响应之前取得第一份目录并登记。"""

    async def acquire_directory() -> AsyncGenerator[Observation[tuple[ObjectDescriptor, ...]]]:
        async with open_observation(runtime.directory()) as observation:
            yield observation

    @app.get("/objects/directory", summary="对象目录（SSE）", response_class=EventSourceResponse, tags=_PROTOCOL)
    async def directory(
        observation: Annotated[Observation[tuple[ObjectDescriptor, ...]], Depends(acquire_directory)],
    ) -> AsyncGenerator[ServerSentEvent]:
        """``GET /objects`` 的观察：先是此刻的目录，之后每次有对象打开或结束；Runtime 结束时 ``ended``。"""
        yield directory_event_value(observation.initial)
        async for current in observation.frames:
            yield directory_event_value(current)
        yield ServerSentEvent(event="ended", data={})


def _mount_observation(app: FastAPI, runtime: Runtime) -> None:
    """单对象流返回响应前取得基线；多对象流先登记观察身份，再由客户端声明对象与续接位置。

    两条都用追赶读法：线上基线要传对象此刻的全部字节，落后的读者在近期增量接得上时只需一份追赶更新
    （:ref:`跟不上的读者：近期增量与基线`）。
    """

    async def acquire(object_id: str) -> AsyncGenerator[Observation[ObservationFrame]]:
        async with open_observation(runtime.watch(object_id, catch_up=True)) as observation:
            yield observation

    @app.get("/object/watch", summary="观察一个对象（SSE）", response_class=EventSourceResponse, tags=_PROTOCOL, responses=error_responses(404, 503))
    async def watch(
        observation: Annotated[Observation[ObservationFrame], Depends(acquire)],
    ) -> AsyncGenerator[ServerSentEvent]:
        """请求依赖持有观察，FastAPI 负责分帧、保活与发送资源。"""
        yield event_value(observation.initial)
        async for frame in observation.frames:
            yield event_value(frame)
        # EventSource 以 EOF 重新连接；领域运行时的永久结束用明确事件表达。
        yield ServerSentEvent(event="closed", data={})

    watches: dict[str, _DeclaredWatch] = {}

    async def open_watch() -> AsyncGenerator[tuple[str, ObjectWatch]]:
        # 观察在返回响应之前建立并登记身份，客户端收到 opened 时声明一定找得到它；
        # 响应结束（包括断线）时注销身份并离开观察。
        with runtime.watch_objects(catch_up=True) as watch:
            identity = secrets.token_urlsafe(16)
            watches[identity] = _DeclaredWatch(watch)
            try:
                yield identity, watch
            finally:
                del watches[identity]

    @app.get("/objects/watch", summary="观察几个对象（SSE）", response_class=EventSourceResponse, tags=_PROTOCOL)
    async def watch_objects(
        opened: Annotated[tuple[str, ObjectWatch], Depends(open_watch)],
    ) -> AsyncGenerator[ServerSentEvent]:
        """一条 SSE 交付一份观察：先是 ``opened``，之后各对象的帧与结束标记。

        观察从空组开始，客户端用 ``PUT /objects/watch/{watch}`` 声明看哪些对象、看不看目录；
        看目录时，目录的变化以 ``directory`` 事件与各对象的帧排在同一条流里。
        Runtime 关闭、每个对象交付最终状态之后发送 ``ended``；客户端据此关闭
        EventSource，不把随后的 EOF 当作临时断线。
        """
        identity, watch = opened
        yield ServerSentEvent(event="opened", data={"watch": identity})
        async for item in watch:
            yield watch_event_value(item)
        yield ServerSentEvent(event="ended", data={})

    @app.put(
        "/objects/watch/{watch}",
        summary="声明一份观察的期望状态",
        response_model=None,
        tags=_PROTOCOL,
        openapi_extra=WATCH_BODY,
        responses={200: {"model": WatchDeclared}, **error_responses(400, 404)},
    )
    async def declare(watch: str, request: Request) -> JSONResponse:
        """以完整期望状态更新一份观察，回答其中没有打开的身份；观察身份不存在时返回 404，客户端重新连接。

        404 只说请求的目标——观察身份——不在。声明里要新加入的身份没有打开时，声明照样生效，那几个身份列在
        回答的 ``absent`` 里（:ref:`声明里有的身份没有打开`）。

        请求体由这里自己读，不交给 FastAPI 的模型参数：它的 422 没有错误信封，页面状态库会把这份裁决当成没到达服务端的
        暂时故障，按退避重发同一份声明。观察身份先查：路径指的目标不在，请求体无从谈起。

        :raises WatchDeclarationError: 请求体不是 ``WatchedObjects``（不是 JSON 对象、字段不合格、暂停了没在看的对象），
            回 400，``phase`` 为 admission。
        """

        target = watches.get(watch)
        if target is None:
            return JSONResponse(
                status_code=404,
                content=error_payload(WatchNotFoundError(watch), phase="admission"),
            )
        try:
            declared = _declaration(await request.body())
        except WatchDeclarationError as error:
            return JSONResponse(status_code=400, content=error_payload(error, phase="admission"))
        # 同一份观察的声明逐个应用，后到的声明在前一份的结果上比较差异。
        async with target.lock:
            absent = await _apply_declaration(target.watch, declared)
        return JSONResponse(WatchDeclared(absent=absent).model_dump())


class WatchNotFoundError(LookupError):
    """HTTP 观察身份不存在：观察流已经结束，或者从未建立。"""


class WatchDeclarationError(ValueError):
    """HTTP 观察的声明不成立：请求体不是 JSON 对象，或不合 ``WatchedObjects``（字段不合格、暂停了没在看的对象）。"""


def _declaration(raw: bytes) -> WatchedObjects:
    try:
        return WatchedObjects.model_validate_json(raw)
    except ValidationError as error:
        raise WatchDeclarationError(f"watch declaration is invalid: {explained(error)}") from error


@dataclass(eq=False)
class _DeclaredWatch:
    watch: ObjectWatch
    lock: anyio.Lock = field(default_factory=anyio.Lock)


async def _apply_declaration(watch: ObjectWatch, declared: WatchedObjects) -> list[str]:
    """逐个身份移除、加入、暂停与恢复，并照声明开关目录；交回要新加入、此刻却没有打开的身份。

    服务端分不出一个没有打开的新身份是写错、重启以后不再打开，还是要等应用按需打开：一个 Runtime 只知道此刻
    开着什么（:ref:`声明里有的身份没有打开`）。所以它不连累同一份声明里的别的身份，只记进回答，由持有它的面板说出来。
    已经在组里的身份没有打开时什么也不报——它可能正在关闭排空，已经离开目录，还列着它的声明（比如折叠了别的
    面板）照常生效；再加入一次接上它此刻开着的那一生，它的最终状态与结束照样在流里交付。

    ``since`` 只交给要新加进组里的身份：它说的是客户端手里有什么，已经在组里的身份读者手里的就是服务端交过的，
    再看它只会让重复的声明有了作用（:ref:`暂停恢复与断线重连`）。
    """

    before = watch.objects
    wanted = dict.fromkeys(declared.objects)
    for object_id in before - wanted.keys():
        watch.remove(object_id)
    absent: list[str] = []
    for object_id in wanted:
        cursor = None if object_id in before else declared.since.get(object_id)
        since = None if cursor is None else (ObjectLife(cursor.runtime, cursor.order), cursor.version)
        try:
            await watch.add(object_id, since=since)
        except ObjectNotFoundError:
            if object_id not in before:
                absent.append(object_id)
    if declared.directory:
        watch.add_directory()
    else:
        watch.remove_directory()
    _apply_pauses(watch, set(declared.paused))
    return absent


def _apply_pauses(watch: ObjectWatch, paused: set[str]) -> None:
    """让组里每个对象的暂停与声明一致：声明里暂停的暂停，其余恢复。"""

    for object_id in watch.objects:
        if object_id in paused and object_id not in watch.paused:
            watch.pause(object_id)
        elif object_id not in paused and object_id in watch.paused:
            watch.resume(object_id)


def _json_object(raw: bytes) -> dict[str, object]:
    """把请求体读成一个 JSON 对象；读不成（不是 JSON、根不是对象、空的）就是请求本身不成立。

    :raises CommandArgumentsError: 映射为 400，``phase`` 为 admission，与信封缺字段同一个结论。
    """

    try:
        value = loads(raw)
    except (JSONDecodeError, UnicodeDecodeError) as error:
        raise CommandArgumentsError(f"request body is not JSON: {error}") from error
    if not isinstance(value, dict):
        raise CommandArgumentsError(f"request body must be a JSON object, not {type(value).__name__}")
    return cast(dict[str, object], value)


def _mount_object_routes(app: FastAPI, runtime: Runtime) -> None:
    """给裸 HTTP 的读者每条命令一条路由：对象与命令在路径里，参数按名字写在请求体里，署名在 ``?caller=``。

    两条都是模板路由，不进 OpenAPI 的自动部分：``/openapi.json`` 按此刻开着的对象把它们展开成具体的路径
    （见 :mod:`hypermorph.http.openapi`）。命令走的是 ``POST /commands`` 那条提交路径，结论相同。
    对象身份可以含 ``/``：``path`` 转换器取到最后一个 ``/commands/`` 为止，命令名是 Python 标识符，不含 ``/``。
    """

    @app.post("/objects/{object_id:path}/commands/{name}", include_in_schema=False)
    async def command(object_id: str, name: str, request: Request, caller: str | None = None) -> Response:
        raw = await request.body()
        values = _json_object(raw) if raw.strip() else {}
        request.state.command = f"command {object_id}.{name}"
        args, kwargs = _by_name(runtime, object_id, name, values)
        return await _submit(runtime, Command(object_id, name, args, kwargs, caller), request, _value_response)

    @app.get("/objects/{object_id:path}/snapshot", include_in_schema=False)
    async def object_snapshot(object_id: str) -> Response:
        return await _snapshot_response(runtime, object_id)

    @app.get("/objects/{object_id:path}/wait", include_in_schema=False)
    async def object_wait(object_id: str, request: Request) -> Response:
        # 查询参数自己读：交给 FastAPI 校验，不合格的回它自己没有错误信封的 422（docs/reference/http-protocol.rst 的长轮询）。
        try:
            timeout = _wait_seconds(request.query_params.get("timeout"))
            after = request.query_params.get("after")
            seen = None if after is None else _seen(after, object_id)
        except WaitRequestError as error:
            return JSONResponse(status_code=400, content=error_payload(error, phase="admission"))
        answer = await _unless_gone(request, lambda: _long_poll(runtime, object_id, seen, timeout))
        if answer is None:
            # 读的人已经走了，这份回答没人收。
            return Response(status_code=499)
        reason, life, snapshot = answer
        head = dumps({"reason": reason, "cursor": _cursor(object_id, life, snapshot.version)}, ensure_ascii=False)
        # Snapshot 用与快照路由同一份编好的字节（frame_bytes 记在帧上），不再解码重编。
        return Response(content=head[:-1].encode() + b', "snapshot": ' + frame_bytes(snapshot) + b"}", media_type="application/json")


def _by_name(runtime: Runtime, object_id: str, name: str, values: Mapping[str, object]) -> tuple[tuple[object, ...], Mapping[str, object]]:
    """把按参数名给出的值照描述排成位置与关键字参数；逐命令路由与信封的 ``values`` 形式共用。

    :raises ObjectNotFoundError: 对象没有打开（映射为 404）。
    :raises CommandArgumentsError: 值排不成这条命令的参数（映射为 400）。
    """

    contract = next((item for item in runtime.describe(object_id).commands if item.name == name), None)
    # 命令不存在时照原样交给 Runtime，由它报 CommandNotFoundError，与 args/kwargs 形式同一个结论。
    return ((), values) if contract is None else command_arguments(contract, values)


async def _command_response(
    runtime: Runtime,
    payload: dict[str, object],
    http: Request,
    deliver: Callable[[CommandResult], Response],
) -> Response:
    """把协议的信封读成命令再提交；信封不合格是请求本身不成立（400）。

    信封有两种形式：按参数名的 ``values`` 由服务端照描述排位，``args``/``kwargs`` 原样交给 Runtime；两种同给时拒绝。
    """

    try:
        request = CommandMessage.model_validate(payload)
    except ValidationError as error:
        raise CommandArgumentsError(f"command message is invalid: {explained(error)}") from error
    if request.values is None:
        args, kwargs = tuple(request.args), cast(Mapping[str, object], request.kwargs)
    else:
        args, kwargs = _by_name(runtime, request.object_id, request.name, cast(Mapping[str, object], request.values))
    return await _submit(runtime, Command(request.object_id, request.name, args, kwargs, request.caller), http, deliver)


async def _submit(
    runtime: Runtime,
    command: Command,
    http: Request,
    deliver: Callable[[CommandResult], Response],
) -> Response:
    """输入绑定、执行与交付各有错误阶段；``deliver`` 构造成功响应，失败不撤销提交。"""

    http.state.command = f"command {command.object_id}.{command.name}"
    descriptor = runtime.describe(command.object_id)
    try:
        result = await runtime.invoke(command)
    except (RuntimeBoundaryError, PublicValueError):
        # 命令存在性、参数绑定与输入解析都由 Runtime 判断，本地调用得出同一结论；
        # 这里只把它们交给对应的异常处理器映射为状态码。
        raise
    except Exception as error:
        defect = error_identifier(type(error)) not in descriptor.errors
        _note_defect(defect, error, http.state.command)
        return JSONResponse(status_code=500 if defect else 422, content=error_payload(error, phase="execution"))
    try:
        return deliver(result)
    except Exception as error:
        raise PublicValueError(str(error), phase="delivery", committed=True) from error


type WaitAnswer = tuple[str, ObjectLife, Snapshot]


class WaitRequestError(ValueError):
    """长轮询的请求不成立：游标认不出或属于别的对象，或者等多久不在范围里。"""


def _wait_seconds(raw: str | None) -> float:
    if raw is None:
        return WAIT_DEFAULT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        raise WaitRequestError(f"timeout must be a number of seconds, got {raw!r}") from None
    if not 0 < seconds <= WAIT_LIMIT_SECONDS:
        raise WaitRequestError(f"timeout must be more than 0 and at most {WAIT_LIMIT_SECONDS:g} seconds, got {raw!r}")
    return seconds


def _cursor(object_id: str, life: ObjectLife, version: int) -> str:
    # 读者见过的那一份：哪个对象、哪一生、第几版。读者原样带回、不必拆开；base64url 让它放进查询参数不必再编码，
    # 带着对象身份，带错了对象当场认出来，而不是被当成“没见过”交回别人的状态。
    raw = dumps([object_id, life.runtime, life.order, version], ensure_ascii=False, separators=(",", ":"))
    return urlsafe_b64encode(raw.encode()).rstrip(b"=").decode()


def _seen(cursor: str, object_id: str) -> tuple[ObjectLife, int]:
    try:
        raw = urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        owner, runtime, order, version = loads(raw)
    except (ValueError, TypeError):
        raise WaitRequestError(f"after is not a cursor this door gave out: {cursor!r}") from None
    if not (isinstance(owner, str) and isinstance(runtime, str) and type(order) is int and type(version) is int):
        raise WaitRequestError(f"after is not a cursor this door gave out: {cursor!r}")
    if owner != object_id:
        raise WaitRequestError(f"after is a cursor of {owner!r}, not of {object_id!r}")
    return ObjectLife(runtime, order), version


async def _long_poll(runtime: Runtime, object_id: str, seen: tuple[ObjectLife, int] | None, timeout: float) -> WaitAnswer:
    """等到出现读者没见过的一份、对象这一生结束或到点；首帧先查。

    用 ``watch_objects`` 而不是先描述再观察：每一项都带着它属于哪一生，取描述与开始观察之间对象关了又开也认得出。
    """

    with runtime.watch_objects() as watch:
        await watch.add(object_id)
        items = aiter(watch)
        first = cast(ObjectItem, await anext(items))
        life = first.life
        current = apply_frame(None, cast(ObservationFrame, first.content))
        if seen != (life, current.version):
            return "changed", life, current
        with anyio.move_on_after(timeout):
            async for item in items:
                content = cast(ObjectItem, item).content
                if isinstance(content, WatchEnd):
                    return "ended", life, current
                current = apply_frame(current, content)
                # 对象关闭时先交一份最终状态再交结束：它可能正是读者见过的那一版，那就接着等到结束。
                if seen != (life, current.version):
                    return "changed", life, current
            # 观察在对象结束以前就停了（Runtime 关闭时先交最终状态与结束，这里是兜底）：交出最后看到的那一份。
            return "ended", life, current
        return "timeout", life, current


async def _unless_gone(request: Request, wait: Callable[[], Awaitable[WaitAnswer]]) -> WaitAnswer | None:
    """运行 ``wait``；读的人先断开时取消它，交回 None。

    请求体已经读完，此后 ASGI 的 receive 只在连接断开时交回 ``http.disconnect``：服务器不会因为断开就取消普通路由，
    所以让等待与它赛跑，门里不留等待。
    """

    answer: WaitAnswer | None = None
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:

        async def leave() -> None:
            while (await request.receive())["type"] != "http.disconnect":
                pass
            tasks.cancel_scope.cancel()

        tasks.start_soon(leave)
        try:
            answer = await wait()
        except Exception as error:  # 交回任务组外面再抛：任务组会把它包进 ExceptionGroup
            failure = error
        finally:
            tasks.cancel_scope.cancel()
    if failure is not None:
        raise failure
    return answer
