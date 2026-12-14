# -*- coding: utf-8 -*-
"""
setup.py - 一键环境准备（手动入口）

`python scripts/setup.py` 显式触发，与 `_auto_install.py` 自动调用走同一套逻辑。
支持选项：
  --dry-run        只检测不安装
  --only pip       只装 pip 依赖
  --only chromium  只装 Chromium
  --with-tesseract 包含 Tesseract
  --check          退出码 0 表示全绿，1 表示缺项
"""

from __future__ import annotations
import argparse
import sys
from pathlib import Path

# v7.4 防御性补丁：禁用 .pyc 生成
sys.dont_write_bytecode = True

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import _auto_install as ai  # noqa: E402
from errors import FriendlyError, check_pip_deps, check_tesseract, check_chromium, check_fonts, check_tessdata  # noqa: E402


BASE_DIR = SCRIPTS_DIR.parent
FONTS_DIR = BASE_DIR / "assets" / "fonts"
TESSDATA_DIR = BASE_DIR / "assets" / "tessdata"


def main():
    parser = argparse.ArgumentParser(description="app-home-monitor 一键环境准备")
    parser.add_argument("--dry-run", action="store_true", help="只检测不装")
    parser.add_argument("--only", choices=["pip", "chromium", "tesseract", "fonts", "tessdata"],
                        help="只装指定项")
    parser.add_argument("--with-tesseract", action="store_true", help="包含 Tesseract")
    parser.add_argument("--check", action="store_true", help="只检测并返回退出码（CI 用）")
    args = parser.parse_args()

    print("=" * 60)
    print("  app-home-monitor 一键环境准备")
    print("=" * 60)
    print()

    if args.dry_run:
        print("🔍 干跑模式：只检测不装")
        print()

    failed = []

    if args.only in (None, "pip"):
        print("[1/5] pip 依赖")
        ok, missing = ai._check_pip_deps()
        if ok:
            print("  ✅ pip 依赖已就位")
        else:
            print(f"  ❌ 缺失: {', '.join(missing)}")
            if not args.dry_run and not args.only:
                if ai._install_pip_deps(missing):
                    print("  ✅ pip 依赖安装完成")
                else:
                    failed.append("pip")
                    print("  ⚠️ pip 依赖安装失败")
            else:
                failed.append("pip")

    if args.only in (None, "chromium"):
        print()
        print("[2/5] Playwright Chromium")
        if ai._check_chromium():
            print("  ✅ Chromium 已就位")
        else:
            print("  ❌ Chromium 未装")
            if not args.dry_run and not args.only:
                if ai._install_chromium():
                    print("  ✅ Chromium 安装完成")
                else:
                    failed.append("chromium")
                    print("  ⚠️ Chromium 安装失败")
            else:
                failed.append("chromium")

    if args.only in (None, "tesseract") or args.with_tesseract:
        print()
        print("[3/5] Tesseract OCR")
        if ai._check_tesseract():
            print("  ✅ Tesseract 已就位")
        else:
            print("  ❌ Tesseract 未装")
            if not args.dry_run:
                if ai._install_tesseract():
                    print("  ✅ Tesseract 安装完成")
                else:
                    failed.append("tesseract")
                    print("  ⚠️ Tesseract 自动安装失败")
                    print("     手动安装: https://github.com/UB-Mannheim/tesseract/wiki")
            else:
                failed.append("tesseract")

    if args.only in (None, "fonts"):
        print()
        print("[4/5] 思源字体")
        missing = ai._check_fonts()
        if not missing:
            print("  ✅ 思源字体已就位")
        else:
            print(f"  ❌ 缺失: {', '.join(missing)}")
            if not args.dry_run and not args.only:
                if ai._install_fonts():
                    print("  ✅ 思源字体下载完成")
                else:
                    failed.append("fonts")
                    print("  ⚠️ 字体下载失败")
            else:
                failed.append("fonts")

    if args.only in (None, "tessdata"):
        print()
        print("[5/5] OCR 语言包")
        missing = ai._check_tessdata()
        if not missing:
            print("  ✅ OCR 语言包已就位")
        else:
            print(f"  ❌ 缺失: {', '.join(missing)}")
            if not args.dry_run and not args.only:
                if ai._install_tessdata():
                    print("  ✅ OCR 语言包下载完成")
                else:
                    failed.append("tessdata")
                    print("  ⚠️ OCR 语言包下载失败")
            else:
                failed.append("tessdata")

    print()
    print("=" * 60)
    if not failed:
        print("🎉 所有依赖就绪！可以开始使用：")
        print("   python scripts/run.py --preset beginner   # 小白套餐")
        print("   python scripts/run.py --apps 天天基金     # 单家")
    else:
        print(f"⚠️ 部分项待补: {', '.join(failed)}")
        print("   重新运行 `python scripts/setup.py` 补齐")
    print("=" * 60)

    if args.check:
        sys.exit(1 if failed else 0)
    sys.exit(1 if failed and not args.dry_run else 0)


if __name__ == "__main__":
    main()
