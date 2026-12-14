"""项目根与源码在哪里。

只在这里数一次层数：测试文件自己从 ``__file__`` 往上数，挪一次目录就全错（:ref:`共用的夹具`）。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "loommux"
