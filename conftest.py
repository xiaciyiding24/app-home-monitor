# -*- coding: utf-8 -*-
"""
conftest.py - pytest 全局配置

v7.4 防御性补丁：禁用 .pyc 生成
  pytest 直接 import 测试模块，绕过 run.py 的 sys.dont_write_bytecode 设置。
  在 conftest.py 强制禁用，确保 `python -m pytest tests/` 不再生成 .pyc 文件。

v10.1 增强：加载后自清理
  conftest.py 自身的 .pyc 在 import 时即写入（晚于 dont_write_bytecode 设置），
  且 pytest 的 -p no:cacheprovider 只禁 .pytest_cache 不禁字节码。
  这里在 conftest 执行时统一清理根/tests/scripts 下的 __pycache__，
  保证交付目录零缓存文件（.pytest_cache / .gitignore / .pyc 全部不允许）。
"""
import sys

# 必须在最早位置设置
sys.dont_write_bytecode = True

import shutil
from pathlib import Path

_ROOT = Path(__file__).resolve().parent


def _clean_pycache():
    for base in (_ROOT, _ROOT / "tests", _ROOT / "scripts"):
        cache = base / "__pycache__"
        if cache.exists():
            shutil.rmtree(cache, ignore_errors=True)
    # 兜底：散落的 .pyc
    for pyc in _ROOT.rglob("*.pyc"):
        try:
            pyc.unlink()
        except OSError:
            pass


_clean_pycache()
