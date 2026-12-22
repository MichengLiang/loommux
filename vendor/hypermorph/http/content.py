"""字节的路：``POST /content`` 收下字节交回 ``Content``，``GET /content/{sha256}`` 交回字节。

为什么大的值走这条路，见 :ref:`二进制的值：大的挪到行外`。

字节与命令分两步走：先上传拿到引用，再把引用当作普通的 JSON 参数交给命令，命令的口子仍然只有三个。上传的请求体
就是字节本身，一次一个文件，不用 multipart。
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.requests import ClientDisconnect

from hypermorph.content import Content, ContentNotFoundError, ContentStore, MediaTypeError
from hypermorph.content.values import MEDIA_TYPE_PATTERN, SHA256_PATTERN
from hypermorph.envelopes import error_payload
from hypermorph.objects.public_values import wire_value

from .openapi import PROTOCOL, error_responses

# 类型是上传者自称的。同源页面不能被一份自称 HTML 的字节塞进脚本：不让浏览器猜类型，也不让它当成能跑脚本的文档。
_UNTRUSTED = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"}
_UPLOAD_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}
_TAGS: list[str | Enum] = [PROTOCOL]


def mount_content(app: FastAPI, contents: ContentStore) -> None:
    """把内容仓的两条路由挂到协议应用上。"""

    @app.post(
        "/content",
        summary="上传一份字节，交回它的引用",
        tags=_TAGS,
        openapi_extra=_UPLOAD_BODY,
        responses={200: {"model": Content}, **error_responses(400)},
    )
    async def upload(request: Request) -> Response:
        """请求体就是字节本身，类型写在 ``Content-Type`` 里（参数去掉；不写就是 ``application/octet-stream``）。

        边收边算摘要、边写进暂存，收完落位；同样的字节再传一次，交回同一个引用，可以放心重试。
        """

        declared = request.headers.get("content-type", "")
        media_type = declared.split(";", 1)[0].strip() or "application/octet-stream"
        try:
            content = await contents.receive(request.stream(), media_type)
        except MediaTypeError as error:
            return JSONResponse(status_code=400, content=error_payload(error, phase="admission"))
        except ClientDisconnect:
            # 对方上传到一半走了：暂存里的半截已经删掉，没有人读这个回答，也不是缺陷，不写日志。
            return Response(status_code=400)
        return JSONResponse(wire_value(content))

    @app.get(
        "/content/{sha256}",
        summary="取回一份字节",
        tags=_TAGS,
        response_class=FileResponse,
        responses=error_responses(400, 404),
    )
    async def download(sha256: str, media_type: Annotated[str | None, Query(alias="type")] = None) -> Response:
        """交回字节，支持 Range。``?type=`` 由读者照值里的 ``media_type`` 写，不写就是 ``application/octet-stream``。"""

        if media_type is not None and not re.fullmatch(MEDIA_TYPE_PATTERN, media_type):
            return JSONResponse(status_code=400, content=error_payload(MediaTypeError(media_type), phase="admission"))
        # 摘要的形状不对，就不可能在内容仓里：同样是 404，也不会变成一条路径。
        reference = Content(sha256=sha256, size=0, media_type="application/octet-stream")
        if not re.fullmatch(SHA256_PATTERN, sha256) or not contents.has(reference):
            return JSONResponse(status_code=404, content=error_payload(ContentNotFoundError(sha256), phase="admission"))
        return FileResponse(contents.path(reference), media_type=media_type or "application/octet-stream", headers=_UNTRUSTED)
