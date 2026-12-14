"""日志的记录：``caplog`` 里 loommux 自己的事件（``event`` 与 ``fields`` 是 ``contract/logs.py`` 定的形状），或当场造一条。"""

import logging
from typing import Any

import pytest


def records(caplog: pytest.LogCaptureFixture, *names: str) -> list[logging.LogRecord]:
    """叫这几个名字的事件，按先后；一个名字都不给时是全部事件。依赖库的话不是事件，不在里面。"""

    return [record for record in caplog.records if (event := getattr(record, "event", None)) and (not names or event in names)]


def written(caplog: pytest.LogCaptureFixture, *names: str) -> list[tuple[str, dict[str, Any]]]:
    """同 :func:`records`，每条只留名字与字段。"""

    return [(record.event, record.fields) for record in records(caplog, *names)]  # pyright: ignore[reportAttributeAccessIssue]


def made(message: str) -> logging.LogRecord:
    """一条不经 logger 的记录：验写法与管道的测试只要它的字。"""

    return logging.makeLogRecord({"name": "loommux.test", "levelno": logging.INFO, "levelname": "INFO", "msg": message})
