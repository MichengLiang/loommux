"""值 ``Content``：一份字节的引用，按 SHA-256 寻址。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any

from annotated_types import Ge
from pydantic import StringConstraints

if TYPE_CHECKING:
    from pydantic import GetJsonSchemaHandler
    from pydantic_core import CoreSchema

CONTENT_FORMAT = "content"
SHA256_PATTERN = "^[0-9a-f]{64}$"
# RFC 6838 的 restricted-name：type/subtype，不带参数。它会原样进 GET 的 Content-Type 头，
# 所以只收这几种字符，分号、空白与换行都进不来。
MEDIA_TYPE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,126}/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,126}$"

# 有名字的类型（PEP 695）：约束跟着类型进 JSON Schema 的 $defs，签名与参考页里读到的是名字，不是一段正则。
type Sha256 = Annotated[str, StringConstraints(pattern=SHA256_PATTERN)]
type MediaType = Annotated[str, StringConstraints(pattern=MEDIA_TYPE_PATTERN)]


@dataclass(frozen=True, slots=True)
class Content:
    """一份字节的引用：内容仓按 ``sha256`` 找到它，``media_type`` 说它是什么。

    它是普通的公开值，能放进字段、``dict``、列表与命令参数，也能声明留存；寿命照引用它的字段说
    （:ref:`二进制的值：大的挪到行外`）。同样的字节摘要相同，所以上传可以放心重试，字节写下以后不变；摘要的形状在三个
    口子上检查，``../`` 进不来，引用变成文件的地址是安全的。名字不在值里：“这是哪张照片”是业务的字段。

    JSON Schema 里它是一个对象，带 ``"format": "content"``：JSON Schema 允许自定义的格式名，校验器只把它当作注解；
    读者（界面、模型读到的描述）据此认出“这是一份内容”。

    :ivar sha256: 字节的 SHA-256，64 位小写十六进制。
    :ivar size: 字节数。
    :ivar media_type: 上传者说它是什么，``type/subtype``，例如 ``image/png``；同一份字节可以被说成不同的类型，
        它跟着这一次引用走。
    """

    sha256: Sha256
    size: Annotated[int, Ge(0)]
    media_type: MediaType

    @classmethod
    def __get_pydantic_json_schema__(cls, schema: CoreSchema, handler: GetJsonSchemaHandler) -> dict[str, Any]:
        generated = handler(schema)
        definition = handler.resolve_ref_schema(generated)
        definition["format"] = CONTENT_FORMAT
        # pydantic 把整段 docstring 放进 description，每份对象描述都会带着这一大段 reST；读者要的只是它是什么，
        # 与命令的 description 取 docstring 首行同理。
        definition["description"] = (cls.__doc__ or "").strip().splitlines()[0]
        return generated
