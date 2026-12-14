# -*- coding: utf-8 -*-
"""
package_build.py - 打包校验（v9 新增，v10.8 接入对账闸）

按用户约束校验整个 skill 目录：
  - 压缩后 ≤ 10 MB
  - 文件总数 ≤ 200
  - selfcheck.py 文档↔代码对账全绿（v10.8：数字写错 / flag 不存在 / requirements
    破损这类漂移，过去靠人眼，现在闸门在打包前自动拦）

排除规则：
  - 目录：__pycache__/、.pytest_cache/、data/、.git/、.claude/
  - 扩展名：.pyc、.tmp、.log、.swp、.bak、.zip（上一轮的打包产物不能进这一轮）
  - 文件名：.DS_Store

用法：
  python scripts/package_build.py              # 校验（不打包）
  python scripts/package_build.py --build      # 校验 + 输出 ../{name}.zip（源码树的上一级）
  python scripts/package_build.py --include-tessdata  # 把 tessdata 一并打入（默认不打入，由 setup.py 自动重下）
  python scripts/package_build.py --skip-selfcheck    # 只量体积，跳过对账闸（应急用）
  python scripts/package_build.py --build --out "D:/发布"  # 指定输出目录

退出码：0 = 通过；1 = 不通过
"""

from __future__ import annotations
import argparse
import sys
import zipfile
from pathlib import Path

# -------- 约束阈值 --------
MAX_SIZE_MB = 10.0
MAX_FILE_COUNT = 200

# -------- 排除规则 --------
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", "data", ".git", ".claude"}
EXCLUDE_EXT = {".pyc", ".tmp", ".log", ".swp", ".bak", ".zip"}
EXCLUDE_FILES = {".DS_Store"}


def collect_files(root: Path, include_tessdata: bool = False):
    """扫描 root，遵循排除规则，返回 (file_count, total_uncompressed_bytes, list_of_paths)"""
    files = []
    for f in root.rglob("*"):
        if f.is_dir():
            continue
        rel = f.relative_to(root)
        # 排除目录
        if any(p in EXCLUDE_DIRS for p in rel.parts):
            continue
        # 默认不打 tessdata（setup.py 自动重下）
        if not include_tessdata and "tessdata" in rel.parts:
            continue
        # 排除扩展名
        if f.suffix in EXCLUDE_EXT:
            continue
        # 排除文件名
        if f.name in EXCLUDE_FILES:
            continue
        files.append(f)
    total_bytes = sum(f.stat().st_size for f in files)
    return len(files), total_bytes, files


def build_zip(root: Path, files: list, out_path: Path):
    """生成 zipfile 到 out_path"""
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(root).as_posix())


def run_selfcheck(root: Path) -> list:
    """跑文档↔代码对账闸，返回未通过项（闸本身崩了也算未通过）"""
    sys.path.insert(0, str(root / "scripts"))
    try:
        import selfcheck
    except Exception as e:
        return [f"selfcheck 无法导入: {e!r}"]
    try:
        return [c for c in selfcheck.check_all() if not c.ok]
    except Exception as e:
        return [f"selfcheck 运行异常: {e!r}"]


def main():
    parser = argparse.ArgumentParser(description="app-home-monitor 包大小/数量校验 + 可选打包")
    parser.add_argument("--build", action="store_true", help="在根目录输出 {name}.zip")
    parser.add_argument("--include-tessdata", action="store_true",
                        help="把 tessdata/*.traineddata 一并打入（默认不打）")
    parser.add_argument("--skip-selfcheck", action="store_true",
                        help="跳过文档↔代码对账闸（应急用，日常勿加）")
    parser.add_argument("--out", type=str, default="",
                        help="zip 输出目录；默认为 skill 目录的上一级，"
                             "这样产物不会落进源码树（否则 selfcheck 的交付卫生检查会 FAIL）")
    args = parser.parse_args()

    # 固定用 scripts/ 上一级作为 root（即 skill 根目录）
    root = Path(__file__).resolve().parent.parent

    failed_checks: list = []
    if not args.skip_selfcheck:
        print("=" * 60)
        print("  第 1 关：文档 ↔ 代码对账（selfcheck）")
        print("=" * 60)
        failed_checks = run_selfcheck(root)
        for c in failed_checks:
            print(f"  ❌ {c.name if hasattr(c, 'name') else c}")
            if hasattr(c, "detail"):
                print(f"       {c.detail}")
        print(f"  {'✅ 全部通过' if not failed_checks else f'❌ {len(failed_checks)} 项漂移'}")
        print()

    count, bytes_total, files = collect_files(root, include_tessdata=args.include_tessdata)
    mb_total = bytes_total / 1024 / 1024

    print("=" * 60)
    print(f"  app-home-monitor 包校验（root={root}）")
    print("=" * 60)
    print(f"  排除规则：")
    print(f"    目录 : {', '.join(sorted(EXCLUDE_DIRS))}")
    print(f"    扩展名: {', '.join(sorted(EXCLUDE_EXT))}")
    print(f"    tessdata: {'包含' if args.include_tessdata else '排除（setup.py 自动重下）'}")
    print()
    print(f"  📦 文件数 : {count}  （阈值 ≤ {MAX_FILE_COUNT}）")
    print(f"  💾 未压缩  : {mb_total:.2f} MB")
    print()

    # 实际打 zipfile 看压缩后大小
    if args.build:
        out_dir = Path(args.out).resolve() if args.out else root.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        zip_path = out_dir / f"{root.name}.zip"
        build_zip(root, files, zip_path)
        z_mb = zip_path.stat().st_size / 1024 / 1024
        print(f"  📦 打包文件 : {zip_path}")
        print(f"  💾 压缩后   : {z_mb:.2f} MB  （阈值 ≤ {MAX_SIZE_MB}）")
    else:
        # 用 zipfile 临时粗算压缩后大小（避免每次打整个包）
        import io
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                z.writestr(f.relative_to(root).as_posix(), f.read_bytes())
        z_mb = len(buf.getvalue()) / 1024 / 1024
        print(f"  💾 预估压缩后: {z_mb:.2f} MB  （阈值 ≤ {MAX_SIZE_MB}）")
        print(f"  📌 跑 `python scripts/package_build.py --build` 真正打包")

    print()

    # 校验阈值
    pass_count = count <= MAX_FILE_COUNT
    pass_size = z_mb <= MAX_SIZE_MB
    pass_check = not failed_checks
    print(f"  ✅ 通过" if (pass_count and pass_size and pass_check) else f"  ❌ 不通过")
    print(f"     · 文件数 {count} {'≤' if pass_count else '>'} {MAX_FILE_COUNT} : {'OK' if pass_count else 'FAIL'}")
    print(f"     · 压缩大小 {z_mb:.2f}MB {'≤' if pass_size else '>'} {MAX_SIZE_MB}MB : {'OK' if pass_size else 'FAIL'}")
    print(f"     · 文档对账 {'已跳过' if args.skip_selfcheck else ('OK' if pass_check else 'FAIL')}")
    print("=" * 60)
    sys.exit(0 if (pass_count and pass_size and pass_check) else 1)


if __name__ == "__main__":
    main()
