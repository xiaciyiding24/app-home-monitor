# -*- coding: utf-8 -*-
"""
cleanup_cache.py - 清理 Python 缓存（用户上传/分发前用）

背景：
  Python 会在 `__pycache__/` 下生成 `.pyc` 字节码缓存。
  多数代码托管/同步工具（如 Claude.ai 文件夹同步、Obsidian Sync 等）
  按扩展名拒绝 .pyc 二进制文件，导致上传失败。

用法：
  python scripts/cleanup_cache.py            # 清理当前 skill 的缓存
  python scripts/cleanup_cache.py --dry-run  # 只看不删

退出码：0 = 已清理（或无缓存），1 = 有缓存但 --dry-run 模式
"""

from __future__ import annotations
import os
import sys
import shutil
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def find_caches(root: Path) -> list:
    """查找所有 __pycache__ 和 .pytest_cache 目录"""
    caches = []
    for path in root.rglob("__pycache__"):
        if path.is_dir():
            caches.append(path)
    for path in root.rglob(".pytest_cache"):
        if path.is_dir():
            caches.append(path)
    # 也找散落的 .pyc（极端情况下 __pycache__ 被删但 .pyc 还在）
    for path in root.rglob("*.pyc"):
        if path.is_file():
            caches.append(path)
    return caches


def main():
    dry_run = "--dry-run" in sys.argv

    print(f"扫描目录: {BASE_DIR}")
    caches = find_caches(BASE_DIR)

    if not caches:
        print("✅ 没有需要清理的缓存（__pycache__ / .pytest_cache / .pyc）")
        return 0

    print(f"\n发现 {len(caches)} 个缓存项：")
    for c in caches:
        rel = c.relative_to(BASE_DIR)
        size = sum(f.stat().st_size for f in c.rglob("*") if f.is_file()) if c.is_dir() else c.stat().st_size
        print(f"  • {rel} ({size // 1024} KB)")

    if dry_run:
        print(f"\n⚠️ --dry-run 模式：未删除。运行 `python scripts/cleanup_cache.py` 实际清理")
        return 1

    print(f"\n开始清理...")
    for c in caches:
        if c.is_dir():
            shutil.rmtree(c, ignore_errors=True)
        else:
            try:
                c.unlink()
            except Exception:
                pass
    print(f"✅ 已清理 {len(caches)} 个缓存项")

    # 再次扫描确认
    remaining = find_caches(BASE_DIR)
    if remaining:
        print(f"⚠️ 仍有 {len(remaining)} 个缓存项未清理（可能被占用）")
        for c in remaining:
            print(f"    {c.relative_to(BASE_DIR)}")
        return 1

    print("✅ 全部清理完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())