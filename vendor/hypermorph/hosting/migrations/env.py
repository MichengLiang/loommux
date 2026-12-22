"""Alembic 执行迁移的入口：连接与表结构由 Hypermorph 从存储说明取。"""

from hypermorph.store.alembic import run_env

run_env()
