# -*- coding: utf-8 -*-
"""test_page_module_extractor.py - 验证纯函数（无浏览器）"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from page_module_extractor import PageModule, modules_by_kind


def test_modules_by_kind_groups():
    mods = [
        PageModule(kind="nav", label="首页"),
        PageModule(kind="nav", label="理财"),
        PageModule(kind="tab", label="基金"),
        PageModule(kind="card", label="基金A"),
        PageModule(kind="entry", label="新人福利"),
    ]
    grouped = modules_by_kind(mods)
    assert len(grouped["nav"]) == 2
    assert len(grouped["tab"]) == 1
    assert len(grouped["card"]) == 1
    assert len(grouped["entry"]) == 1


def test_modules_by_kind_empty():
    grouped = modules_by_kind([])
    assert all(v == [] for v in grouped.values())


def test_page_module_default_fields():
    m = PageModule(kind="nav", label="首页")
    assert m.link_url == ""
    assert m.selector == ""


def test_selectors_defined():
    """所有选择器常量都应非空"""
    from page_module_extractor import NAV_SELECTORS, CARD_SELECTORS, ENTRY_SELECTORS, TAB_SELECTORS
    assert len(NAV_SELECTORS) >= 3
    assert len(CARD_SELECTORS) >= 3
    assert len(ENTRY_SELECTORS) >= 3
    assert len(TAB_SELECTORS) >= 3
