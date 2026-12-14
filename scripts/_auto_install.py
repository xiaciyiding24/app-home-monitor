# -*- coding: utf-8 -*-
"""
_auto_install.py - 首次运行自动安装（小白友好·核心）

被 run.py 在每个命令入口最先调用；如果检测到环境缺失，
自动补齐 pip deps / Playwright Chromium / Tesseract / 字体 / tessdata。

设计原则：
1. **静默补齐**：能装的直接装好，过程中打印进度
2. **能装就装，不能装就提示**：winget/choco 不可用 → 打印友好指引
3. **幂等**：每次跑都先检测，已装的不重复装
4. **可关闭**：通过环境变量 APP_HOME_MONITOR_SKIP_AUTOINSTALL=1 关闭
5. **失败不阻塞主流程**：仅在 STRICT 模式下才 raise

环境变量：
- APP_HOME_MONITOR_SKIP_AUTOINSTALL=1  跳过自动安装
- APP_HOME_MONITOR_AUTOINSTALL_STRICT=1  任何缺失都 raise（默认只 warn）
"""

from __future__ import annotations
import os
import sys
import subprocess
import shutil
import urllib.request
from pathlib import Path
from typing import Tuple, List, Optional


SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS_DIR.parent
FONTS_DIR = BASE_DIR / "assets" / "fonts"
TESSDATA_DIR = BASE_DIR / "assets" / "tessdata"
REQUIREMENTS = SCRIPTS_DIR / "requirements.txt"

# 思源字体下载源（GitHub release）
FONT_DOWNLOADS = {
    "SourceHanSansCN-Regular.otf": "https://github.com/adobe-fonts/source-han-sans/releases/download/2.004R/SourceHanSansCN-Regular.otf",
    "SourceHanSansCN-Bold.otf": "https://github.com/adobe-fonts/source-han-sans/releases/download/2.004R/SourceHanSansCN-Bold.otf",
    "SourceHanSerifCN-Regular.otf": "https://github.com/adobe-fonts/source-han-serif/releases/download/2.001R/SourceHanSerifCN-Regular.otf",
    "SourceHanSerifCN-Bold.otf": "https://github.com/adobe-fonts/source-han-serif/releases/download/2.001R/SourceHanSerifCN-Bold.otf",
}


def _log(msg: str) -> None:
    print(f"  [自动安装] {msg}", flush=True)


def _should_skip() -> bool:
    """是否跳过自动安装"""
    return os.environ.get("APP_HOME_MONITOR_SKIP_AUTOINSTALL", "").strip() == "1"


def _is_strict() -> bool:
    """是否严格模式（缺失则 raise）"""
    return os.environ.get("APP_HOME_MONITOR_AUTOINSTALL_STRICT", "").strip() == "1"


# ============================================================
# 单项检测 + 补齐
# ============================================================
def _check_pip_deps() -> Tuple[bool, List[str]]:
    """检测 pip 依赖；返回 (ok, missing_pkgs)

    BUG FIX(v7.5-10): 曾在此处重复维护一份 8 项清单，漏掉 openai 和
    playwright-stealth —— 结果 auto_install 跑完，--with-llm-comment 仍会
    在 `from openai import OpenAI` 处崩。现从 deps.py 单一真源读取，
    必需 + 可选一并安装（可选项装失败不阻塞主流程）。
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from deps import ALL_DEPS, REQUIRED_DEPS, find_missing

    missing = find_missing(ALL_DEPS)
    # ok 只看必需项：可选项缺失不应阻断
    required_missing = find_missing(REQUIRED_DEPS)
    return (len(required_missing) == 0, missing)


def _install_pip_deps(missing: List[str]) -> bool:
    """用 pip 装缺失的包"""
    if not missing:
        return True
    _log(f"正在安装 pip 依赖: {', '.join(missing)}")
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"] + missing
    try:
        result = subprocess.run(cmd, timeout=300)
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        _log("⚠️ pip 安装超时（>300s）")
        return False
    except Exception as e:
        _log(f"⚠️ pip 安装失败: {e}")
        return False


def _check_chromium() -> bool:
    """检测 Playwright Chromium 是否可用

    检测三件事（必须全过才算 OK）：
    1. 完整 chromium 可执行文件存在
    2. chrome-headless-shell 可执行文件存在（headless=True 走这个）
    3. 实际能 launch 起来

    BUG FIX: 原实现写死 chromium_headless_shell-1228 路径，playwright
    升级到 1.50+ 后目录名变成 -1230/-1237 等不同 build 号，导致检测失败。
    改为动态扫描 ms-playwright/ 下所有 chromium_headless_shell-* 目录。
    """
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            # 1. 检查完整 chromium
            chromium_path = p.chromium.executable_path
            if not chromium_path or not os.path.exists(chromium_path):
                return False

            # 2. 检查 headless-shell：动态扫描 ms-playwright/ 下所有 build 目录
            # 路径格式: ms-playwright/chromium_headless_shell-{build}/chrome-headless-shell-{platform}/chrome-headless-shell(.exe)
            base_dir = Path(chromium_path).parent.parent.parent  # ms-playwright/
            headless_shell_found = False
            if base_dir.exists():
                # 动态匹配任意 build 版本的目录
                import glob
                pattern = str(base_dir / "chromium_headless_shell-*" / "chrome-headless-shell-*")
                matches = glob.glob(pattern)
                for hs_dir in matches:
                    # 找目录里的实际可执行文件
                    candidates = list(Path(hs_dir).glob("chrome-headless-shell*"))
                    if candidates and any(c.exists() and os.access(c, os.X_OK) for c in candidates):
                        headless_shell_found = True
                        break
                    # Windows 上可能没 X_OK 权限，但文件存在即可
                    if candidates and any(c.exists() for c in candidates):
                        headless_shell_found = True
                        break

            if not headless_shell_found:
                # 兜底：尝试用 launch(headless=False) 验证完整 chromium 可用
                try:
                    browser = p.chromium.launch(headless=False)
                    browser.close()
                    return True
                except Exception:
                    return False

            # 3. 实际 launch 测试
            try:
                browser = p.chromium.launch(headless=True)
                browser.close()
                return True
            except Exception:
                return False
    except Exception:
        return False


def _install_chromium() -> bool:
    """下载 Playwright Chromium（含 headless-shell）

    v1.40+ 默认 headless 走 chrome-headless-shell 而不是完整 chromium，
    必须两个都装。"""
    _log("正在下载 Playwright Chromium（完整版 + headless-shell）...")
    success = True
    for variant in ["chromium", "chromium-headless-shell"]:
        _log(f"  - playwright install {variant}")
        cmd = [sys.executable, "-m", "playwright", "install", variant]
        try:
            result = subprocess.run(cmd, timeout=600)
            if result.returncode != 0:
                _log(f"  ⚠️ {variant} 安装失败 (rc={result.returncode})")
                success = False
        except subprocess.TimeoutExpired:
            _log(f"  ⚠️ {variant} 下载超时（>600s）")
            success = False
        except Exception as e:
            _log(f"  ⚠️ {variant} 下载失败: {e}")
            success = False
    return success


def _check_tesseract() -> bool:
    """检测 Tesseract 是否在 PATH、TESSERACT_CMD 或常见安装目录"""
    env_cmd = os.environ.get("TESSERACT_CMD", "").strip()
    if env_cmd:
        return os.path.exists(env_cmd)
    if shutil.which("tesseract"):
        return True
    if sys.platform.startswith("win"):
        common_paths = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Tesseract-OCR", "tesseract.exe"),
        ]
        return any(os.path.exists(p) for p in common_paths if p)
    return False


def _install_tesseract() -> bool:
    """尝试自动装 Tesseract（Windows: winget/choco；macOS: brew）"""
    if sys.platform.startswith("win"):
        for pkg_mgr in ["winget", "choco"]:
            if shutil.which(pkg_mgr):
                _log(f"用 {pkg_mgr} 装 Tesseract-OCR...")
                if pkg_mgr == "winget":
                    cmd = ["winget", "install", "--id", "UB-Mannheim.TesseractOCR", "--silent", "--accept-package-agreements", "--accept-source-agreements"]
                else:  # choco
                    cmd = ["choco", "install", "tesseract", "-y", "--no-progress"]
                try:
                    result = subprocess.run(cmd, timeout=600)
                    if result.returncode == 0:
                        return True
                except Exception as e:
                    _log(f"{pkg_mgr} 装失败: {e}")
        _log("⚠️ 没法自动装 Tesseract（需要 winget/choco 或管理员权限）")
        _log("   手动安装: https://github.com/UB-Mannheim/tesseract/wiki")
        return False
    elif sys.platform == "darwin":
        if shutil.which("brew"):
            # BUG FIX(v7.5-21): 曾传 --with-chinese-simplified，Homebrew 2021 起
            # 已移除全部 --with-* 选项，该命令直接报错退出 → macOS 装不上 Tesseract。
            # 现按标准命令安装，中文语言包由后续 _install_tessdata 下载补齐。
            _log("用 brew 装 tesseract（中文语言包随后自动补齐）...")
            try:
                result = subprocess.run(["brew", "install", "tesseract"], timeout=600)
                return result.returncode == 0
            except Exception as e:
                _log(f"brew 装失败: {e}")
        return False
    else:  # linux
        for pm in ["apt-get", "yum", "dnf", "pacman"]:
            if shutil.which(pm):
                _log(f"用 {pm} 装 tesseract（含中文）...")
                if pm == "apt-get":
                    cmd = ["sudo", "apt-get", "install", "-y", "tesseract-ocr", "tesseract-ocr-chi-sim"]
                elif pm in ("yum", "dnf"):
                    cmd = ["sudo", pm, "install", "-y", "tesseract", "tesseract-langpack-chi_sim"]
                else:  # pacman
                    cmd = ["sudo", "pacman", "-S", "--noconfirm", "tesseract", "tesseract-data-chi_sim"]
                try:
                    result = subprocess.run(cmd, timeout=600)
                    if result.returncode == 0:
                        return True
                except Exception as e:
                    _log(f"{pm} 装失败: {e}")
        return False


def _check_fonts() -> List[str]:
    """检测缺失的思源字体"""
    needed = ["SourceHanSansCN-Regular.otf", "SourceHanSansCN-Bold.otf",
              "SourceHanSerifCN-Regular.otf", "SourceHanSerifCN-Bold.otf"]
    return [f for f in needed if not (FONTS_DIR / f).exists()]


def _install_fonts() -> bool:
    """下载思源字体到 assets/fonts/"""
    missing = _check_fonts()
    if not missing:
        return True
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    _log(f"下载 {len(missing)} 个思源字体到 {FONTS_DIR} ...")
    success = 0
    for fname in missing:
        url = FONT_DOWNLOADS.get(fname)
        if not url:
            continue
        target = FONTS_DIR / fname
        try:
            _log(f"  - 下载 {fname} ...")
            urllib.request.urlretrieve(url, target)
            if target.exists() and target.stat().st_size > 1024 * 1024:  # > 1MB
                success += 1
        except Exception as e:
            _log(f"  ⚠️ {fname} 下载失败: {e}")
    return success == len(missing)


def _check_tessdata() -> List[str]:
    """检测缺失的 tessdata 语言包"""
    needed = ["chi_sim.traineddata", "eng.traineddata"]
    return [f for f in needed if not (TESSDATA_DIR / f).exists()]


def _install_tessdata() -> bool:
    """下载 Tesseract 语言包"""
    missing = _check_tessdata()
    if not missing:
        return True
    TESSDATA_DIR.mkdir(parents=True, exist_ok=True)
    base = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/"
    urls = {"chi_sim.traineddata": base + "chi_sim.traineddata",
            "eng.traineddata": base + "eng.traineddata"}
    _log(f"下载 {len(missing)} 个 OCR 语言包到 {TESSDATA_DIR} ...")
    success = 0
    for fname in missing:
        target = TESSDATA_DIR / fname
        try:
            _log(f"  - 下载 {fname} ...")
            urllib.request.urlretrieve(urls[fname], target)
            if target.exists() and target.stat().st_size > 1024 * 100:  # > 100KB
                success += 1
        except Exception as e:
            _log(f"  ⚠️ {fname} 下载失败: {e}")
    return success == len(missing)


# ============================================================
# 主流程
# ============================================================
def auto_install(quiet: bool = False) -> dict:
    """自动检测并补齐所有依赖

    Returns:
        dict: 每项安装状态 {"pip": bool, "chromium": bool, "tesseract": bool,
                            "fonts": bool, "tessdata": bool}
    """
    if _should_skip():
        return {"skipped": True}

    status = {}

    # 1. pip deps
    if not quiet:
        _log("检测 pip 依赖...")
    ok, missing = _check_pip_deps()
    if ok:
        status["pip"] = True
        if not quiet:
            _log("✅ pip 依赖已就位")
    else:
        status["pip"] = _install_pip_deps(missing)
        if not status["pip"] and _is_strict():
            raise RuntimeError(f"pip 依赖安装失败: {missing}")

    # 2. Chromium
    if not quiet:
        _log("检测 Playwright Chromium...")
    if _check_chromium():
        status["chromium"] = True
        if not quiet:
            _log("✅ Chromium 已就位")
    else:
        status["chromium"] = _install_chromium()
        if not status["chromium"] and _is_strict():
            raise RuntimeError("Chromium 安装失败")

    # 3. Tesseract
    if not quiet:
        _log("检测 Tesseract OCR...")
    if _check_tesseract():
        status["tesseract"] = True
        if not quiet:
            _log("✅ Tesseract 已就位")
    else:
        status["tesseract"] = _install_tesseract()
        if not status["tesseract"] and _is_strict():
            raise RuntimeError("Tesseract 安装失败")

    # 4. Fonts
    if not quiet:
        _log("检测思源字体...")
    missing_fonts = _check_fonts()
    if not missing_fonts:
        status["fonts"] = True
        if not quiet:
            _log("✅ 思源字体已就位")
    else:
        status["fonts"] = _install_fonts()
        if not status["fonts"] and _is_strict():
            raise RuntimeError(f"字体下载失败: {missing_fonts}")

    # 5. Tessdata
    if not quiet:
        _log("检测 OCR 语言包...")
    missing_tess = _check_tessdata()
    if not missing_tess:
        status["tessdata"] = True
        if not quiet:
            _log("✅ OCR 语言包已就位")
    else:
        status["tessdata"] = _install_tessdata()
        if not status["tessdata"] and _is_strict():
            raise RuntimeError(f"OCR 语言包下载失败: {missing_tess}")

    if not quiet:
        all_ok = all(v for v in status.values() if isinstance(v, bool))
        print()
        if all_ok:
            _log("🎉 所有依赖就绪，可以开始使用！")
        else:
            failed = [k for k, v in status.items() if v is False]
            _log(f"⚠️ 部分项安装失败: {', '.join(failed)}")
            _log("   可继续运行（部分功能可能降级），或运行 `python scripts/setup.py` 手动重试")
        print()

    return status


if __name__ == "__main__":
    auto_install(quiet=False)
