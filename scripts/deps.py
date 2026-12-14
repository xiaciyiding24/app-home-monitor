# -*- coding: utf-8 -*-
"""
deps.py - 依赖清单唯一真源（v7.5 新增）

BUG FIX(v7.5-10): 之前依赖清单有三份且互相不一致：
  - errors.check_pip_deps       9 个（含 openai，把可选依赖当必需）
  - _auto_install._check_pip_deps 8 个（缺 openai → --with-llm-comment 运行时崩）
  - requirements.txt            11 个（多出 playwright-stealth、schedule）
其中 schedule 全代码库无任何 import（定时用的是 croniter），属陈旧条目。

现统一到本模块：
  REQUIRED_DEPS —— 缺了就跑不起来，check 时 raise
  OPTIONAL_DEPS —— 缺了自动降级，auto_install 会尽力装但不阻塞

键为 import 名，值为 pip 包名（两者常不同，如 docx → python-docx）。
"""

from __future__ import annotations
from typing import Dict, List, Tuple

# 核心依赖：缺任意一个都无法完成"爬取 → OCR → 出 Word"主流程
#
# v10.8 剔除 bs4 / lxml：全代码库（scripts + tests）零 import —— HTML 解析一律
# 走 Playwright 的 DOM 求值，从不落地静态解析。它们挂在必需项里会让
# --check-env --strict 在"其实完全能跑"的机器上误报，并让 auto_install 白装
# lxml 这种带二进制的大轮子。
REQUIRED_DEPS: Dict[str, str] = {
    "playwright": "playwright",       # 浏览器驱动
    "docx": "python-docx",            # Word 生成
    "PIL": "Pillow",                  # 图片处理
    "pytesseract": "pytesseract",     # OCR
    "fontTools": "fonttools",         # 字体子集化（嵌入体积）
}

# 可选依赖：缺失时自动降级，不应让 --check-env / --strict 失败
OPTIONAL_DEPS: Dict[str, str] = {
    # 定时表达式；缺失时 scheduler 退回 cron_fallback 的纯标准库解析器
    # （v10.8 从必需降为可选：此前无 pip 环境的机器完全无法 --schedule）
    "croniter": "croniter",
    # 视觉模型校验 + --with-llm-comment 自动点评；缺失降级为纯 OCR / 纯统计点评
    "openai": "openai",
    # 反爬隐身；缺失时 scraper.py 会跳过 Stealth 直接用 UA 伪装
    "playwright_stealth": "playwright-stealth",
    # Word 报告 4.3 板块的趋势折线图（matplotlib）
    # 缺失时 _add_trend_chart 走 Image 替代或跳过该板块，不阻断主流程
    "matplotlib": "matplotlib",
    # OCR 自适应二值化（ocr_extractor.preprocess_image）；缺失跳过该步、精度略降
    "numpy": "numpy",
    # MCP SDK；缺失时 mcp_server 的 stdio 走内置行分隔 JSON-RPC 实现
    "mcp": "mcp",
    # ===== v8/v9 阶段2：视频深度采集可选依赖（缺失降级）=====
    # 注：当前 video_extractor.py 已删除（v9 删除），这三个包挂在 deps 里暂作占位，
    # 等阶段2 实装视频采集时连同 stub 一起恢复。中间过度期 auto_install 不会自动装它们。
    # "cv2": "opencv-python-headless",   # 视频抽帧兜底（ffmpeg 缺失时）
    # "yt_dlp": "yt-dlp",                # 视频下载（抖音/B站等复杂源）
    # "whisper": "openai-whisper",       # 视频 ASR 转文字
}

# auto_install 会尝试安装的全部包（可选项失败不阻塞）
ALL_DEPS: Dict[str, str] = {**REQUIRED_DEPS, **OPTIONAL_DEPS}


def find_missing(deps: Dict[str, str]) -> List[str]:
    """返回 deps 中未安装的 pip 包名列表"""
    missing = []
    for mod, pkg in deps.items():
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    return missing


def check_deps() -> Tuple[List[str], List[str]]:
    """返回 (缺失的必需包, 缺失的可选包)"""
    return find_missing(REQUIRED_DEPS), find_missing(OPTIONAL_DEPS)
