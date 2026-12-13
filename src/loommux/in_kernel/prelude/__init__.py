"""kernel 里生来就有的能力：不用导入、开机就在的写法与名字，一样一个模块，各是一个 IPython 扩展。

准入看三条，缺一不进：要被人记着去加载就会想不起来用；跟着 loommux 走，到哪台电脑都一样，只靠标准库、IPython 与 loommux 自己；
使用者写格子时直接碰得到它。属于某个工作区的（体征、shellwork）放那里的 ``.loommux/startup/``；使用者看不见的水电（记录器、守夜人、
补回执）平铺在 :mod:`loommux.in_kernel`。见 :doc:`/explanation/prelude`。
"""
