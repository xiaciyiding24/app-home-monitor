# -*- coding: utf-8 -*-
"""test_package_build_v9.py - 包大小/数量合规校验 + deps.py / requirements.txt 同步校验"""
import os
import sys
import zipfile
import tempfile
import pytest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


# ============================================================
# 包大小 / 数量校验
# ============================================================
def test_package_size_under_10mb():
    """包压缩后必须 ≤ 10 MB"""
    from package_build import collect_files
    root = Path(__file__).resolve().parent.parent
    count, total_bytes, files = collect_files(root, include_tessdata=False)

    # 用 zipfile 模拟压缩后大小
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.writestr(f.relative_to(root).as_posix(), f.read_bytes())
    z_mb = len(buf.getvalue()) / 1024 / 1024
    assert z_mb <= 10.0, f"BUG 回归：包压缩后 {z_mb:.2f}MB 超过 10MB 阈值"


def test_package_file_count_under_200():
    """包文件总数必须 ≤ 200"""
    from package_build import collect_files
    root = Path(__file__).resolve().parent.parent
    count, _, _ = collect_files(root, include_tessdata=False)
    assert count <= 200, f"BUG 回归：包文件数 {count} 超过 200 阈值"


def test_package_excludes_tessdata_by_default():
    """默认排除 tessdata（setup.py 自动重下，不需要打包）"""
    from package_build import collect_files
    root = Path(__file__).resolve().parent.parent
    _, _, files = collect_files(root, include_tessdata=False)
    rels = [f.relative_to(root).as_posix() for f in files]
    assert not any(".traineddata" in p for p in rels), "tessdata/*.traineddata 应被排除"


def test_package_includes_tessdata_when_requested():
    """--include-tessdata 时应包括 .traineddata（若本地存在）"""
    from package_build import collect_files
    root = Path(__file__).resolve().parent.parent
    tessdata_dir = root / "assets" / "tessdata"
    has_any = tessdata_dir.exists() and any(tessdata_dir.glob("*.traineddata"))
    if not has_any:
        pytest.skip("本地 .traineddata 已被清理（setup.py 仍会自动重下），跳过")
    _, _, files = collect_files(root, include_tessdata=True)
    rels = [f.relative_to(root).as_posix() for f in files]
    assert any(".traineddata" in p for p in rels), "--include-tessdata 时应包含 .traineddata"


def test_package_excludes_pycache_and_data():
    """必须排除 __pycache__/、data/、.pytest_cache/"""
    from package_build import collect_files
    root = Path(__file__).resolve().parent.parent
    _, _, files = collect_files(root, include_tessdata=False)
    rels = [f.relative_to(root).as_posix() for f in files]
    assert not any("__pycache__" in p for p in rels), "__pycache__ 应被排除"
    assert not any(p.startswith("data/") for p in rels), "data/ 应被排除"
    assert not any(".pytest_cache" in p for p in rels), ".pytest_cache 应被排除"


# ============================================================
# deps.py / requirements.txt 同步校验
# ============================================================
def test_deps_has_no_dead_optional_video_libs():
    """v9 修复：cv2/yt_dlp/whisper 在 v8 标阶段2 后已无任何 import，留着只是凑数 → 验证它们已注释"""
    from deps import OPTIONAL_DEPS
    for dead in ("cv2", "yt_dlp", "whisper"):
        assert dead not in OPTIONAL_DEPS, (
            f"BUG 回归：{dead} 仍在 OPTIONAL_DEPS，但整库 0 import，"
            "属陈旧条目（v9 删除占位 video_extractor.py 时应同步注释掉）"
        )


def test_deps_optional_has_matplotlib():
    """v9 修复：matplotlib 是 word_exporter._add_trend_chart 真实依赖，必须在 OPTIONAL"""
    from deps import OPTIONAL_DEPS
    assert "matplotlib" in OPTIONAL_DEPS, (
        "BUG 回归：matplotlib 未列入 OPTIONAL_DEPS，"
        "但 word_exporter._add_trend_chart 会用到"
    )


def test_requirements_txt_includes_matplotlib():
    """requirements.txt 应与 deps.py 同步：含 matplotlib"""
    root = Path(__file__).resolve().parent.parent
    req = (root / "scripts" / "requirements.txt").read_text(encoding="utf-8")
    assert "matplotlib" in req, "requirements.txt 漏配 matplotlib（word_exporter 趋势图会崩）"


def test_requirements_txt_excludes_schedule():
    """v7.5 修复：schedule 全代码库 0 import，不应在 requirements.txt 中以包规格形式出现"""
    import re
    root = Path(__file__).resolve().parent.parent
    req = (root / "scripts" / "requirements.txt").read_text(encoding="utf-8")
    # 只查 "^schedule[>=<~]" 形式（实际包规格）；注释里有 "v7.5 移除 schedule" 是合法的
    matches = re.findall(r"^schedule\s*[>=<~]", req, flags=re.MULTILINE)
    assert not matches, (
        f"BUG 回归：requirements.txt 含 schedule 包规格 {matches}（全库 0 import）"
    )


def test_requirements_txt_excludes_dead_video_libs():
    """v9 修复：cv2/yt-dlp/whisper 应不在 requirements.txt"""
    root = Path(__file__).resolve().parent.parent
    req = (root / "scripts" / "requirements.txt").read_text(encoding="utf-8")
    for dead in ("opencv-python-headless", "yt-dlp", "openai-whisper"):
        assert dead not in req, (
            f"BUG 回归：{dead} 仍在 requirements.txt，跟 deps.py 不同步"
        )
