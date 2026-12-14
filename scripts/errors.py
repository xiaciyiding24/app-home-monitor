# -*- coding: utf-8 -*-
"""
errors.py - 人话报错（小白友好）

替换所有 `except Exception as e: print(e)` 为 FriendlyError，
每条错误包含：code（机器识别）+ why（人话解释）+ next_step（下一步该做什么）。

使用：
    from errors import FriendlyError, raise_friendly

    try:
        import pytesseract
        pytesseract.get_tesseract_version()
    except Exception:
        raise_friendly("OCR_MISSING", context="pytesseract")
"""

from __future__ import annotations
import os
import sys
import shutil
import subprocess
from typing import Optional


# ============================================================
# 错误码常量
# ============================================================
class ErrorCode:
    OCR_MISSING = "OCR_MISSING"               # Tesseract OCR 未安装
    CHROMIUM_MISSING = "CHROMIUM_MISSING"     # Playwright Chromium 未下载
    PYTHON_DEPS_MISSING = "PYTHON_DEPS_MISSING"  # pip 依赖未装齐
    FONT_MISSING = "FONT_MISSING"             # 思源字体未下载
    TESSDATA_MISSING = "TESSDATA_MISSING"     # OCR 中文语言包缺失
    ANTICRAWL_TRIGGERED = "ANTICRAWL_TRIGGERED"  # 网站反爬拦截
    LOGIN_WALL = "LOGIN_WALL"                 # 需要登录
    APP_NOT_FOUND = "APP_NOT_FOUND"           # 用户输入的 APP 不在册
    ENV_INCOMPLETE = "ENV_INCOMPLETE"         # 整体环境不完整
    NETWORK_ERROR = "NETWORK_ERROR"           # 网络异常
    SCRAPER_INIT_FAILED = "SCRAPER_INIT_FAILED"  # 浏览器启动失败
    PYTHON_NOT_FOUND = "PYTHON_NOT_FOUND"     # python 不在 PATH
    # ===== v8 新增错误码 =====
    VIDEO_TOOL_MISSING = "VIDEO_TOOL_MISSING"   # 视频采集工具（yt-dlp/ffmpeg/opencv）缺失
    MEDIA_BLOCKED = "MEDIA_BLOCKED"             # 财经媒体反爬拦截
    SOCIAL_LOGIN_WALL = "SOCIAL_LOGIN_WALL"     # 自媒体平台登录墙


# ============================================================
# FriendlyError 异常
# ============================================================
class FriendlyError(Exception):
    """人话报错异常

    Attributes:
        code: 错误码（机器识别，便于日志聚合）
        why: 为什么出错（人话解释）
        next_step: 下一步该做什么（可执行的指引）
    """

    def __init__(self, code: str, why: str, next_step: str,
                 detail: Optional[str] = None, auto_fix: Optional[callable] = None):
        self.code = code
        self.why = why
        self.next_step = next_step
        self.detail = detail
        self.auto_fix = auto_fix  # 可选：自动修复函数
        super().__init__(self._format())

    def _format(self) -> str:
        parts = [
            "",
            "❌ 出了点小问题（{}）".format(self.code),
            "",
            f"   为什么：{self.why}",
        ]
        if self.detail:
            parts.append(f"   详情：{self.detail}")
        parts.extend([
            "",
            f"   下一步：{self.next_step}",
            "",
        ])
        return "\n".join(parts)

    def __str__(self) -> str:
        return self._format()

    def try_auto_fix(self) -> bool:
        """尝试自动修复；返回 True 表示已修复"""
        if self.auto_fix is None:
            return False
        try:
            return bool(self.auto_fix())
        except Exception:
            return False


def raise_friendly(code: str, **kwargs) -> None:
    """便捷 raise：根据 code 选 preset 抛出 FriendlyError

    Examples:
        raise_friendly("OCR_MISSING", context="pytesseract")
    """
    msg = _PRESET_MESSAGES.get(code)
    if msg is None:
        raise FriendlyError(code, f"未知错误码: {code}", "请到 GitHub issue 反馈")
    why, next_step = msg
    if "why" in kwargs:
        why = kwargs.pop("why")
    if "next_step" in kwargs:
        next_step = kwargs.pop("next_step")
    # v10.3 清理: 显式 pop detail/auto_fix——此前 `setdefault(pop(...))` 是无操作
    # 且残留的未知 kwargs 会透传给 __init__ 抛 TypeError
    detail = kwargs.pop("detail", None)
    auto_fix = kwargs.pop("auto_fix", None)
    if kwargs:
        raise TypeError(f"raise_friendly 不支持的参数: {sorted(kwargs)}")
    raise FriendlyError(code, why, next_step, detail=detail, auto_fix=auto_fix)


# ============================================================
# 预设错误消息
# ============================================================
_PRESET_MESSAGES = {
    ErrorCode.OCR_MISSING: (
        "系统找不到 Tesseract OCR 引擎，所以轮播图里的广告语读不出来。",
        "运行 `python scripts/setup.py --with-tesseract` 自动装；"
        "或手动安装 Tesseract-OCR（Windows: https://github.com/UB-Mannheim/tesseract/wiki）"
        "并设置 TESSERACT_CMD 环境变量。",
    ),
    ErrorCode.CHROMIUM_MISSING: (
        "Playwright 的浏览器没装好（v1.40+ 需要 chrome-headless-shell 才能用 headless 模式）。",
        "运行 `python scripts/setup.py` 自动装完整版 + headless-shell；"
        "或手动跑 `playwright install chromium && playwright install chromium-headless-shell`。",
    ),
    ErrorCode.PYTHON_DEPS_MISSING: (
        "Python 依赖没装齐。",
        "运行 `pip install -r scripts/requirements.txt` 安装依赖；"
        "或运行 `python scripts/setup.py` 一键装。",
    ),
    ErrorCode.FONT_MISSING: (
        "思源字体没找到，生成的 Word 文档可能字体显示异常。",
        "运行 `python scripts/setup.py` 自动下载；"
        "或手动从 https://github.com/adobe-fonts/source-han-sans/releases 下载"
        "4 个 OTF 字体放到 assets/fonts/ 目录。",
    ),
    ErrorCode.TESSDATA_MISSING: (
        "OCR 中文语言包缺失，识别中文广告语会失败。",
        "运行 `python scripts/setup.py` 自动补；"
        "或在 Tesseract 安装时勾选 'Chinese (Simplified)' 语言包。",
    ),
    ErrorCode.ANTICRAWL_TRIGGERED: (
        "网站检测到我们是机器人，把我们挡了。这一家今天就跳过。",
        "明天再跑，或减少爬取数量（如 --apps 天天基金）；不会影响其他 APP。",
    ),
    ErrorCode.LOGIN_WALL: (
        "这家 APP 的首页内容必须登录才能看，公开 Web 拿不到。",
        "已在 Word 报告里给出 '手动截图补充指引'，"
        "按指引放入 data/carousel_images/{APP名}/ 即可。",
    ),
    ErrorCode.APP_NOT_FOUND: (
        "你输入的 APP 名称没在册，可能是拼写错或暂未支持。",
        "运行 `python scripts/run.py --list-apps` 查看全部支持的 APP 名称。",
    ),
    ErrorCode.ENV_INCOMPLETE: (
        "环境检测发现缺失项。",
        "运行 `python scripts/setup.py` 一键补齐；"
        "或运行 `python scripts/run.py --check-env` 查看详情。",
    ),
    ErrorCode.NETWORK_ERROR: (
        "网络请求失败，可能是网站临时不可用。",
        "稍后重试；或检查代理/VPN 设置。",
    ),
    ErrorCode.SCRAPER_INIT_FAILED: (
        "Playwright 浏览器启动失败。",
        "运行 `playwright install chromium` 装浏览器；"
        "或运行 `python scripts/setup.py` 一键装。",
    ),
    ErrorCode.PYTHON_NOT_FOUND: (
        "系统找不到 python 命令。",
        "安装 Python 3.9+ 并加入 PATH："
        "https://www.python.org/downloads/（安装时勾选 'Add Python to PATH'）。",
    ),
}


# ============================================================
# 环境检查函数（用 raise_friendly 抛出）
# ============================================================
def check_python() -> str:
    """检查 Python 解释器；返回版本号；缺失则 raise"""
    py = sys.executable
    if not py or not os.path.exists(py):
        raise_friendly(ErrorCode.PYTHON_NOT_FOUND)
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def check_pip_deps() -> dict:
    """检查 pip 依赖；返回 {name: ok}；必需项缺失 raise

    BUG FIX(v7.5-10): 清单改为从 deps.py 单一真源读取，不再与
    _auto_install / requirements.txt 各写一份。openai 归为可选依赖
    （缺失时视觉校验与 LLM 点评自动降级），不再让主流程失败。
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from deps import REQUIRED_DEPS, OPTIONAL_DEPS, find_missing

    missing = find_missing(REQUIRED_DEPS)
    status = {pkg: pkg not in missing for pkg in REQUIRED_DEPS.values()}
    # 可选依赖只记录状态，不阻塞
    optional_missing = find_missing(OPTIONAL_DEPS)
    for pkg in OPTIONAL_DEPS.values():
        status[pkg] = pkg not in optional_missing

    if missing:
        raise_friendly(
            ErrorCode.PYTHON_DEPS_MISSING,
            detail=f"缺失: {', '.join(missing)}",
        )
    return status


def check_tesseract() -> str:
    """检查 Tesseract；返回路径；缺失 raise"""
    try:
        from ocr_extractor import _ensure_tesseract
        if not _ensure_tesseract():
            raise_friendly(
                ErrorCode.OCR_MISSING,
                detail="Tesseract 未安装或不可用（PATH / TESSERACT_CMD / 常见安装目录均未找到）",
            )
        import pytesseract
        path = pytesseract.get_tesseract_version()
        return str(path)
    except FriendlyError:
        raise
    except Exception as e:
        raise_friendly(
            ErrorCode.OCR_MISSING,
            detail=f"pytesseract 报错: {e}",
        )


def check_chromium() -> bool:
    """检查 Playwright Chromium 是否安装；缺失 raise

    v1.40+ headless=True 走 chrome-headless-shell，需要单独装。
    本检测检查完整 chromium 二进制 + 实际 launch 能力。
    """
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            chromium_path = p.chromium.executable_path
            if not chromium_path or not os.path.exists(chromium_path):
                raise_friendly(
                    ErrorCode.CHROMIUM_MISSING,
                    detail=f"找不到: {chromium_path}",
                )
            # 实际 launch 测试
            try:
                browser = p.chromium.launch(headless=True)
                browser.close()
                return True
            except Exception as e:
                err = str(e)
                if "Executable doesn't exist" in err or "chrome-headless-shell" in err:
                    raise_friendly(
                        ErrorCode.CHROMIUM_MISSING,
                        detail=err[:200],
                    )
                # 完整 chromium 可用但 headless-shell 缺失时，fallback 检测
                try:
                    browser = p.chromium.launch(headless=False)
                    browser.close()
                    return True
                except Exception as e2:
                    raise_friendly(
                        ErrorCode.SCRAPER_INIT_FAILED,
                        detail=f"headless + 非 headless 均失败: {e2}"[:200],
                    )
    except FriendlyError:
        raise
    except Exception as e:
        raise_friendly(
            ErrorCode.SCRAPER_INIT_FAILED,
            detail=str(e)[:200],
        )


def check_fonts(fonts_dir: str) -> dict:
    """检查思源字体；返回 {filename: ok}；缺失 raise

    BUG FIX(v7.5-9): 曾硬编码 4 个 SourceHanSansCN-* 文件名，而真正干活的
    font_embedder.get_default_font_configs 接受 5+ 种别名（SourceHanSansSC-*、
    NotoSans*、.ttf 等）。装了 SC 命名的字体时，嵌入明明成功，check_fonts 却
    报 FONT_MISSING，--check-env / setup 永远绿不了。现改为复用同一份发现逻辑。
    """
    if not os.path.isdir(fonts_dir):
        raise_friendly(ErrorCode.FONT_MISSING, detail=f"目录不存在: {fonts_dir}")

    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from font_embedder import get_default_font_configs
        configs = get_default_font_configs(fonts_dir)
    except ImportError:
        configs = []

    found = {}
    for cfg in configs or []:
        for role in ("regular", "bold", "italic", "bold_italic"):
            path = cfg.get(role)
            if path and os.path.exists(path):
                found[os.path.basename(path)] = True

    if not found:
        raise_friendly(
            ErrorCode.FONT_MISSING,
            detail=f"{fonts_dir} 下未找到任何可用的中文字体"
                   f"（支持 SourceHanSansCN-* / SourceHanSansSC-* / NotoSans* 等命名）",
        )
    return found


def check_tessdata(tessdata_dir: str) -> dict:
    """检查 OCR 中文语言包；缺失 raise"""
    if not os.path.isdir(tessdata_dir):
        raise_friendly(ErrorCode.TESSDATA_MISSING, detail=f"目录不存在: {tessdata_dir}")
    needed = ["chi_sim.traineddata", "eng.traineddata"]
    missing = [f for f in needed if not os.path.exists(os.path.join(tessdata_dir, f))]
    if missing:
        raise_friendly(
            ErrorCode.TESSDATA_MISSING,
            detail=f"缺失: {', '.join(missing)}",
        )
    return {f: True for f in needed}


# ============================================================
# 工具函数
# ============================================================
def is_windows() -> bool:
    return sys.platform.startswith("win")


def has_cmd(cmd: str) -> bool:
    """检查系统命令是否可用"""
    return shutil.which(cmd) is not None


def run_cmd(cmd: list, check: bool = False, timeout: int = 300) -> tuple:
    """运行命令；返回 (returncode, stdout, stderr)"""
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout, check=check,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", f"命令超时 (>{timeout}s)"
    except Exception as e:
        return -1, "", f"命令失败: {e}"


if __name__ == "__main__":
    # 自测：触发各类错误
    print("FriendlyError 自测")
    print("=" * 50)
    try:
        raise_friendly(ErrorCode.OCR_MISSING)
    except FriendlyError as e:
        print(str(e))

