"""类型检查器与编辑器读的名字表；运行时 ``__init__.py`` 的 ``lazy_loader.attach_stub`` 从同一份生出按需导入。"""

from . import domains as domains
from . import python as python
from . import spec as spec
from . import typescript as typescript
from .python import python_projection as python_projection
from .spec import ProjectionSpec as ProjectionSpec
from .typescript import typescript_projection as typescript_projection
