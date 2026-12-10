"""托管看板的 registry 条目读的状态类型：装进应用的是这一份 TypeScript，不手抄 ``Hosting`` 的 TypedDict。

它是 SDK 给自己的 registry 生成的，不是给使用者的接口，所以住在私有模块里；门禁以
``python -m hypermorph.clients.projection check hypermorph.hosting._projection:PROJECTION`` 核对（:ref:`生成物写在哪里、怎样核对`）。
"""

from pathlib import Path

from hypermorph.clients.projection import ProjectionSpec

from .hosting import Hosting

PROJECTION = ProjectionSpec((Hosting,), typescript=Path(__file__).parents[1] / "javascript/registry/hosting/types.ts")
