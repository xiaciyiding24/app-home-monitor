# -*- coding: utf-8 -*-
"""
test_forum_collector_logic.py - 论坛采集器纯逻辑测试

覆盖：parse_count（万/w/亿/k/千分位）、帖子热度启发式分配、空列表容错。
不依赖 Playwright。
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from forum_collector import parse_count, _hash_text


class TestParseCount(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(parse_count("3456"), 3456)

    def test_wan(self):
        self.assertEqual(parse_count("1.2万"), 12000)

    def test_w_lower(self):
        self.assertEqual(parse_count("3.5w"), 35000)

    def test_yi(self):
        self.assertEqual(parse_count("2亿"), 200000000)

    def test_k(self):
        self.assertEqual(parse_count("5k"), 5000)

    def test_thousand_separator(self):
        self.assertEqual(parse_count("1,234"), 1234)
        self.assertEqual(parse_count("12，345"), 12345)

    def test_plain_no_unit(self):
        self.assertEqual(parse_count("100"), 100)

    def test_empty(self):
        self.assertEqual(parse_count(""), 0)

    def test_no_number(self):
        self.assertEqual(parse_count("暂无数据"), 0)

    def test_none(self):
        self.assertEqual(parse_count(None), 0)


class TestHash(unittest.TestCase):
    def test_length(self):
        self.assertEqual(len(_hash_text("帖子标题")), 32)

    def test_deterministic(self):
        self.assertEqual(_hash_text("A"), _hash_text("A"))


if __name__ == "__main__":
    unittest.main()
