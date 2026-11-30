"""``python -m kernel_wait`` 运行命令行，与 ``kernel-wait`` 是同一组命令。"""

import sys

from kernel_wait.cli import main

if __name__ == "__main__":
    sys.exit(main())
