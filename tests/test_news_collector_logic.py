# -*- coding: utf-8 -*-
"""
test_news_collector_logic.py - 新闻采集器纯逻辑测试

覆盖：标题清洗、日期解析、正文提取兜底、content_hash、空列表容错。
不依赖 Playwright / 真实网络（用 fake page 桩）。
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from news_collector import _clean_title, _parse_date, _hash_text, extract_article_body
from app_registry import AppConfig


class FakeEl:
    """最小元素桩"""

    def __init__(self, text="", href=None):
        self._text = text
        self._href = href

    def inner_text(self):
        return self._text

    def query_selector(self, sel):
        return None

    def evaluate(self, js):
        return "A" if "tagName" in js else True


class FakePage:
    def __init__(self, body_text=""):
        self._body = body_text
        self._el = None

    def query_selector(self, sel):
        return self._el

    def inner_text(self, sel):
        return self._body

    def query_selector_all(self, sel):
        return []


class TestCleanTitle(unittest.TestCase):
    def test_whitespace_collapse(self):
        self.assertEqual(_clean_title("  标题\n  测试  "), "标题 测试")

    def test_bracket_removed(self):
        self.assertEqual(_clean_title("[公告] 新产品发布"), "新产品发布")

    def test_empty(self):
        self.assertEqual(_clean_title(""), "")


class TestParseDate(unittest.TestCase):
    def test_full(self):
        self.assertEqual(_parse_date("2026年7月30日 12:30"), "2026-7-30 12:30")

    def test_slash(self):
        self.assertEqual(_parse_date("2026/07/30"), "2026-07-30")

    def test_no_date(self):
        self.assertEqual(_parse_date("无日期文本"), "")

    def test_empty(self):
        self.assertEqual(_parse_date(""), "")


class TestHash(unittest.TestCase):
    def test_hash_length(self):
        self.assertEqual(len(_hash_text("测试文本")), 32)

    def test_hash_deterministic(self):
        self.assertEqual(_hash_text("同一文本"), _hash_text("同一文本"))

    def test_hash_different(self):
        self.assertNotEqual(_hash_text("A"), _hash_text("B"))

    def test_hash_empty(self):
        self.assertEqual(len(_hash_text("")), 32)


class TestExtractBody(unittest.TestCase):
    def test_content_selector(self):
        page = FakePage()
        page._el = FakeEl(text="这是一段超过二十字的正文内容用于测试摘要提取是否正确")
        cfg = AppConfig(key="csb", name="中国证券报", category="财经媒体",
                        url="https://www.cs.com.cn/", scrapable="full",
                        needs_js=False, ua_type="desktop",
                        product_selector="", carousel_selector="", notes="",
                        content_selector=".content")
        body = extract_article_body(page, cfg)
        self.assertTrue(len(body) >= 20)
        self.assertIn("正文内容", body)

    def test_fallback_body(self):
        page = FakePage(body_text="兜底正文内容足够长超过二十字用于测试")
        cfg = AppConfig(key="csb", name="中国证券报", category="财经媒体",
                        url="https://www.cs.com.cn/", scrapable="full",
                        needs_js=False, ua_type="desktop",
                        product_selector="", carousel_selector="", notes="")
        body = extract_article_body(page, cfg)
        self.assertIn("兜底正文", body)

    def test_truncate_500(self):
        long_text = "字" * 2000
        page = FakePage()
        page._el = FakeEl(text=long_text)
        cfg = AppConfig(key="csb", name="中国证券报", category="财经媒体",
                        url="https://www.cs.com.cn/", scrapable="full",
                        needs_js=False, ua_type="desktop",
                        product_selector="", carousel_selector="", notes="",
                        content_selector=".content")
        body = extract_article_body(page, cfg)
        self.assertLessEqual(len(body), 500)


if __name__ == "__main__":
    unittest.main()
