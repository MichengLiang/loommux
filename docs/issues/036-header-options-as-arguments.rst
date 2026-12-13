# 036 照说明把 full_output、timeout 写成 MCP 参数，拒收的话没说该写在格子头

:发现: 2026-12-13，小汤，stumbles 第一次盘点
:代码版本: ``8db9251``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:影响: 读工具说明写 MCP 参数的模型：第一格被拒，重写一遍
:涉及: ``src/loommux/door/mcp/tools.py:143-166``

## 现象与复现

.. code-block:: text

   cell(source="print(1)", full_output=true)

   1 validation error for call[cell]
   full_output
     Unexpected keyword argument [type=unexpected_keyword_argument, input_value=True, input_type=bool]
       For further information visit https://errors.pydantic.dev/2.14/v/unexpected_keyword_argument

12-04 到 12-12 有 26 次：dsh 的 deepseek-flash 写 ``full_output`` 11 次、``timeout``（多半连同 ``silence``）11 次，Claude 的
claude-sonnet-5-5 写 ``kernel`` 4 次。同一段时间 claude-opus-5-5 交了约 1.7 万格、gpt-6.2-sol 约 2,500 格，一次都没有。多数在下一格就改成写进格子头。

## 原因

工具的描述是 ``cell`` 的 docstring 整段接上“经 MCP”那一句（``docs/explanation/guidance.rst``）：前面的 ``:param full_output:``、
``:param timeout:`` 说的是格子里的 Python 写法，末尾才说“这里只收一个参数 ``source``”。有的模型照前面写了（推断：从各家模型的差别看）。

拒收的是 pydantic 的原话，它只说“没料到这个参数”，不说这件事该怎样说。

## 修复要守住的

* 拒收时说出对应的写法：``full_output`` → 第一行 ``%%loommux --full-output``；``timeout`` → ``--wait``；``silence`` → ``--silence``；
  ``kernel`` → ``--kernel``；``watches`` → ``--watch``。对应关系取自格子头的解析器那一处，不另写一张表。
* 工具的 schema 照旧只有 ``source``：``docs/explanation/mcp.rst`` 已经否掉“另开结构化参数”，理由仍在。
* 别的不认识的参数照旧拒收。
