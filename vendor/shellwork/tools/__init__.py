"""Everyday commands that come with a way to read their report.

A tool here is two things: how its command is written so that it reports in a
structure, and how that structure is read.  Everything else is the Job that
:func:`shellwork.run` returns.  Arguments are the command line's own, passed on
as they are: whoever knows the tool knows the function.
"""

from shellwork.tools._git import git_log, git_status
from shellwork.tools._pyright import basedpyright
from shellwork.tools._pytest import pytest
from shellwork.tools._ruff import ruff

__all__ = ("basedpyright", "git_log", "git_status", "pytest", "ruff")
