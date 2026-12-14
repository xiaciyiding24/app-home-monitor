# -*- coding: utf-8 -*-
"""
test_text_analysis.py - 文本分析与情感分析测试（纯逻辑）

覆盖：词典情感正负/中性、主题分类、批量分析、无 key 降级、模型路径 mock。
"""

import sys
import os
import unittest
from dataclasses import dataclass, field
from typing import List

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from text_analysis import (lexicon_sentiment, classify_topic,
                           analyze_sentiment_batch, summarize_opinions,
                           text_model_available)


class TestLexiconSentiment(unittest.TestCase):
    def test_positive(self):
        label, score = lexicon_sentiment("业绩超预期增长创新高")
        self.assertEqual(label, "positive")
        self.assertGreater(score, 0)

    def test_negative(self):
        label, score = lexicon_sentiment("净值大跌投资者亏损")
        self.assertEqual(label, "negative")
        self.assertLess(score, 0)

    def test_neutral(self):
        label, score = lexicon_sentiment("今日市场走势平稳")
        self.assertEqual(label, "neutral")
        self.assertEqual(score, 0.0)

    def test_empty(self):
        label, score = lexicon_sentiment("")
        self.assertEqual(label, "neutral")
        self.assertEqual(score, 0.0)

    def test_None(self):
        label, score = lexicon_sentiment(None)
        self.assertEqual(label, "neutral")


class TestClassifyTopic(unittest.TestCase):
    def test_fund_issue(self):
        self.assertEqual(classify_topic("新基金募集成立"), "基金发行")

    def test_performance(self):
        self.assertEqual(classify_topic("业绩收益率跑赢基准"), "业绩表现")

    def test_regulation(self):
        self.assertEqual(classify_topic("收到监管处罚罚单"), "监管合规")

    def test_other(self):
        self.assertEqual(classify_topic("今天天气不错"), "其他")


class TestBatchSentiment(unittest.TestCase):
    def test_batch_dict_only(self):
        items = [
            {"text": "业绩超预期", "org": "招行", "source_type": "website"},
            {"text": "净值大跌", "org": "某基金", "source_type": "forum"},
        ]
        results = analyze_sentiment_batch(items, with_model=False)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["sentiment"], "positive")
        self.assertEqual(results[1]["sentiment"], "negative")
        self.assertFalse(results[0]["verified"])

    def test_batch_with_model_no_key(self):
        """无 VISION_API_KEY 时 with_model 自动降级词典"""
        import os
        saved = os.environ.get("VISION_API_KEY")
        os.environ.pop("VISION_API_KEY", None)
        try:
            items = [{"text": "业绩增长", "org": "A"}]
            results = analyze_sentiment_batch(items, with_model=True)
            self.assertFalse(results[0]["verified"])
            self.assertEqual(results[0]["sentiment"], "positive")
        finally:
            if saved:
                os.environ["VISION_API_KEY"] = saved

    def test_batch_empty(self):
        self.assertEqual(analyze_sentiment_batch([]), [])

    def test_batch_skips_blank(self):
        results = analyze_sentiment_batch([{"text": "  ", "org": "A"}])
        self.assertEqual(results, [])


class TestTextModelAvailable(unittest.TestCase):
    def test_no_key(self):
        import os
        saved = os.environ.get("VISION_API_KEY")
        os.environ.pop("VISION_API_KEY", None)
        try:
            self.assertFalse(text_model_available())
        finally:
            if saved:
                os.environ["VISION_API_KEY"] = saved

    def test_blank_key(self):
        import os
        saved = os.environ.get("VISION_API_KEY")
        os.environ["VISION_API_KEY"] = "   "
        try:
            self.assertFalse(text_model_available())
        finally:
            if saved:
                os.environ["VISION_API_KEY"] = saved
            else:
                os.environ.pop("VISION_API_KEY", None)


class TestSummarizeOpinions(unittest.TestCase):
    def test_empty(self):
        r = summarize_opinions([])
        self.assertEqual(r["total"], 0)

    @dataclass
    class P:
        title: str = ""
        content: str = ""

    def test_with_posts(self):
        posts = [self.P(title="基金业绩大涨", content="增长"),
                 self.P(title="净值大跌", content="亏损")]
        r = summarize_opinions(posts)
        self.assertEqual(r["total"], 2)
        self.assertEqual(r["sentiment_dist"]["positive"], 1)
        self.assertEqual(r["sentiment_dist"]["negative"], 1)
        self.assertTrue(r["highlights"])


if __name__ == "__main__":
    unittest.main()
