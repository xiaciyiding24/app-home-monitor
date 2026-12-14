# -*- coding: utf-8 -*-
"""
page_module_extractor.py - 页面模块抽取（导航 / 卡片 / 活动入口）

从公开 Web/H5 首页提取非登录即可见的展示信息：

1. nav  - 顶部/底部导航
2. card - 卡片（产品/资讯/活动卡）
3. entry - 活动/促销入口
4. tab  - 频道切换 tab

策略：
- 多选择器逐个尝试，命中即用
- 限制每个类别最多 N 项，避免长尾污染
- 文本 trim 后 ≥ 2 字符才保留
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Optional, Iterable, TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page


@dataclass
class PageModule:
    """单个页面模块"""
    kind: str                # nav / card / entry / tab
    label: str               # 显示文本
    link_url: str = ""       # 链接 URL
    selector: str = ""       # 用于追溯


# 通用选择器（多套 fallback）
# BUG FIX(v7.5-13): "[role='tab']" 曾同时出现在 NAV_SELECTORS 和 TAB_SELECTORS，
# 同一批元素被记两遍（一次 kind="nav"、一次 kind="tab"）。seen 集合按
# (text, href) 去重，跨 kind 拦不住 → Word 报告里 8 个 tab 变成 16 条。
# role=tab 语义上就是 tab，只保留在 TAB_SELECTORS。
NAV_SELECTORS = [
    "nav a", ".navbar a", ".nav a", "[class*='nav'] a", ".tabs a", ".tab a",
    "[role='navigation'] a",
]

CARD_SELECTORS = [
    "[class*='card'] a", "[class*='card-item']", "[class*='card-wrap'] a",
    ".product-item a", ".fund-item a", ".info-item a", ".pro-item a",
    "article a", ".article-item a",
]

ENTRY_SELECTORS = [
    "[class*='entry']", "[class*='activity']", "[class*='promo']",
    "[class*='banner'] a", "[class*='quick']", "[class*='shortcut']",
    ".icon-entry", "[class*='entrance']",
]

TAB_SELECTORS = [
    ".tab-item", "[class*='tab-item']", "[role='tab']",
    ".channel-item", "[class*='category'] a",
]

MAX_ITEMS_PER_KIND = 20  # 每类最多 20 条，避免长尾


def _extract_with_selectors(page: "Page", selectors: Iterable[str], kind: str) -> List[PageModule]:
    """按选择器列表逐个尝试，返回命中的模块"""
    seen = set()
    modules: List[PageModule] = []
    for sel in selectors:
        try:
            loc = page.locator(sel)
            count = loc.count()
            for i in range(min(count, MAX_ITEMS_PER_KIND * 2)):  # 多扫一些用于去重
                if len(modules) >= MAX_ITEMS_PER_KIND:
                    break
                try:
                    el = loc.nth(i)
                    text = (el.inner_text() or "").strip()
                    if not text or len(text) < 2 or len(text) > 60:
                        continue
                    # 链接
                    try:
                        href = el.get_attribute("href") or ""
                    except Exception:
                        href = ""
                    key = (text.lower(), href)
                    if key in seen:
                        continue
                    seen.add(key)
                    modules.append(PageModule(
                        kind=kind, label=text, link_url=href, selector=sel,
                    ))
                except Exception:
                    continue
        except Exception:
            continue
        if len(modules) >= MAX_ITEMS_PER_KIND:
            break
    return modules


def extract_page_modules(page: "Page", app_key: str = "") -> List[PageModule]:
    """从页面提取所有模块

    Args:
        page: Playwright Page 实例
        app_key: APP 标识（可选，用于日志）

    Returns:
        list[PageModule]
    """
    modules: List[PageModule] = []

    # 导航
    navs = _extract_with_selectors(page, NAV_SELECTORS, "nav")
    modules.extend(navs)

    # tab
    tabs = _extract_with_selectors(page, TAB_SELECTORS, "tab")
    modules.extend(tabs)

    # 卡片
    cards = _extract_with_selectors(page, CARD_SELECTORS, "card")
    modules.extend(cards)

    # 入口
    entries = _extract_with_selectors(page, ENTRY_SELECTORS, "entry")
    modules.extend(entries)

    return modules


def extract_modules_safe(page: "Page", app_key: str = "", timeout: int = 10) -> List[PageModule]:
    """extract_page_modules 的安全封装：单模块失败不阻塞整体

    Args:
        timeout: 单个选择器查询的超时秒数。
            BUG FIX(v7.5-14): 该参数曾是死参数（声明后从未使用，调用方也不传），
            文档承诺有超时保护实际没有 —— 页面卡住时这里会一直等 Playwright
            的默认 30s。现落实为 page 级默认超时，并在返回前恢复原值。

    Returns:
        list[PageModule]
    """
    prev_timeout = None
    try:
        try:
            page.set_default_timeout(max(1, int(timeout)) * 1000)
            prev_timeout = 30_000  # Playwright 默认 30s，用于结束后恢复
        except Exception:
            pass
        return extract_page_modules(page, app_key)
    except Exception as e:
        # 单页失败也要返回空而不是 raise
        if app_key:
            print(f"  ⚠️ {app_key} 页面模块抽取失败: {e}")
        return []
    finally:
        if prev_timeout is not None:
            try:
                page.set_default_timeout(prev_timeout)
            except Exception:
                pass


def modules_by_kind(modules: List[PageModule]) -> dict:
    """按 kind 分组"""
    grouped: dict = {"nav": [], "tab": [], "card": [], "entry": []}
    for m in modules:
        grouped.setdefault(m.kind, []).append(m)
    return grouped


if __name__ == "__main__":
    # 自测（无浏览器只测纯函数）
    from page_module_extractor import modules_by_kind
    test_mods = [
        PageModule(kind="nav", label="首页"),
        PageModule(kind="nav", label="理财"),
        PageModule(kind="card", label="基金A"),
        PageModule(kind="card", label="基金B"),
        PageModule(kind="entry", label="新人福利"),
    ]
    grouped = modules_by_kind(test_mods)
    assert len(grouped["nav"]) == 2
    assert len(grouped["card"]) == 2
    assert len(grouped["entry"]) == 1
    print("✅ page_module_extractor self-test passed")
