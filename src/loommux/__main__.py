"""``python -m loommux`` 运行命令行，与 ``loommux`` 是同一组命令。"""

import sys

from loommux.cli import main

if __name__ == "__main__":
    sys.exit(main())
