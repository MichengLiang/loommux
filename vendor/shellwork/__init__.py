"""Public Shellwork API.

Importing this module only assembles Python objects. Process creation and
background supervision begin when a task is accepted by ``run``
or ``Popen``.
"""

from shellwork.api import run, set_default_engine
from shellwork.engine import ExecutionEngine
from shellwork.job import Job
from shellwork.popen import Popen
from shellwork.registry import jobs
from shellwork.tools import basedpyright, git_log, git_status, pytest, ruff

__all__ = (
    "ExecutionEngine",
    "Job",
    "Popen",
    "basedpyright",
    "git_log",
    "git_status",
    "jobs",
    "pytest",
    "ruff",
    "run",
    "set_default_engine",
)
