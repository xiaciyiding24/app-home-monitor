# -*- coding: utf-8 -*-
"""
test_commentary_v8.py - v8 点评引擎测试（纯逻辑，Fake 数据）

覆盖：跨源对比（公司维度/平台维度）、舆情热点、情感分析、空数据容错。
"""

import sys
import os
import unittest
from dataclasses import dataclass, field
from typing import List

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from commentary_engine import (cross_source_summary, public_opinion_hotspots,
                               sentiment_analysis, generate_full_commentary,
                               _lexicon_sentiment)


@dataclass
class FakeNews:
    title: str = ""
    summary: str = ""
    content_hash: str = ""


@dataclass
class FakePost:
    title: str = ""
    content: str = ""
    reply_count: int = 0
    like_count: int = 0
    view_count: int = 0


@dataclass
class FakeTextAd:
    ad_text: str = ""


@dataclass
class FakeVideo:
    title: str = ""
    video_url: str = ""


@dataclass
class FakeFrame:
    ocr_text: str = ""
    vision_result: dict = None


@dataclass
class FakeResult:
    app_key: str = ""
    app_name: str = ""
    category: str = ""
    source_type: str = "app"
    products: List = field(default_factory=list)
    carousel_frames: List = field(default_factory=list)
    page_modules: List = field(default_factory=list)
    news: List = field(default_factory=list)
    posts: List = field(default_factory=list)
    text_ads: List = field(default_factory=list)
    videos: List = field(default_factory=list)
    screenshot_path: str = ""
    success: bool = True


def _mixed_results():
    r1 = FakeResult(app_key="cmb_web", app_name="招商银行官网", category="官网深爬",
                    source_type="website",
                    carousel_frames=[FakeFrame(ocr_text="新人理财首投立享")],
                    text_ads=[FakeTextAd(ad_text="限时理财7天")],
                    news=[FakeNews(title="招行发布新产品", summary="业绩超预期增长")])
    r2 = FakeResult(app_key="guba", app_name="东方财富股吧", category="财经论坛",
                    source_type="forum",
                    posts=[FakePost(title="某基金回撤净值大跌", content="投资者亏损",
                                    reply_count=500, view_count=5000)])
    return [r1, r2]


class TestLexiconSentiment(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(_lexicon_sentiment("业绩超预期增长创新高"), "positive")

    def test_negative(self):
        self.assertEqual(_lexicon_sentiment("净值大跌投资者亏损"), "negative")

    def test_neutral(self):
        self.assertEqual(_lexicon_sentiment("今日无大事"), "neutral")

    def test_empty(self):
        self.assertEqual(_lexicon_sentiment(""), "neutral")


class TestCrossSourceSummary(unittest.TestCase):
    def test_company_ads(self):
        r = cross_source_summary(_mixed_results())
        self.assertIn("招商银行官网", r["company_ads"])
        # 招商官网：1帧 + 1文字广告 = 2
        self.assertEqual(r["company_ads"]["招商银行官网"], 2)

    def test_company_news(self):
        r = cross_source_summary(_mixed_results())
        self.assertEqual(r["company_news"]["招商银行官网"], 1)

    def test_platform_activity(self):
        r = cross_source_summary(_mixed_results())
        self.assertIn("website", r["platform_activity"])
        self.assertIn("forum", r["platform_activity"])

    def test_highlights(self):
        r = cross_source_summary(_mixed_results())
        self.assertTrue(r["highlights"])

    def test_empty(self):
        r = cross_source_summary([])
        self.assertEqual(r["company_ads"], {})
        self.assertEqual(r["highlights"], [])

    def test_ad_spend_proxy_sorted(self):
        r = cross_source_summary(_mixed_results())
        self.assertEqual(r["ad_spend_proxy"][0][0], "招商银行官网")


class TestPublicOpinionHotspots(unittest.TestCase):
    def test_total_posts(self):
        r = public_opinion_hotspots(_mixed_results())
        self.assertEqual(r["total_posts"], 1)

    def test_hot_posts_ranked(self):
        r = public_opinion_hotspots(_mixed_results())
        self.assertEqual(len(r["hot_posts"]), 1)
        self.assertEqual(r["hot_posts"][0]["reply"], 500)

    def test_highlights_present(self):
        r = public_opinion_hotspots(_mixed_results())
        self.assertTrue(r["highlights"])

    def test_empty(self):
        r = public_opinion_hotspots([])
        self.assertEqual(r["total_posts"], 0)
        self.assertEqual(r["hot_posts"], [])


class TestSentimentAnalysis(unittest.TestCase):
    def test_org_sentiment(self):
        r = sentiment_analysis(_mixed_results())
        # 招行：positive（超预期/增长）
        self.assertIn("招商银行官网", r["org_sentiment"])
        self.assertGreater(r["org_sentiment"]["招商银行官网"].get("positive", 0), 0)

    def test_negative_list(self):
        r = sentiment_analysis(_mixed_results())
        self.assertTrue(r["negative_list"])
        self.assertEqual(r["negative_list"][0][0], "东方财富股吧")

    def test_empty(self):
        r = sentiment_analysis([])
        self.assertEqual(r["org_sentiment"], {})

    def test_highlights_warn_negative(self):
        r = sentiment_analysis(_mixed_results())
        self.assertTrue(any("负面" in h for h in r["highlights"]))


class TestGenerateFullCommentaryV8(unittest.TestCase):
    def test_has_v8_keys(self):
        r = generate_full_commentary(_mixed_results())
        self.assertIn("cross_source", r)
        self.assertIn("opinion", r)
        self.assertIn("sentiment", r)

    def test_highlights_merged(self):
        r = generate_full_commentary(_mixed_results())
        self.assertTrue(r["highlights"])

    def test_empty_results(self):
        r = generate_full_commentary([])
        self.assertIn("cross_source", r)


if __name__ == "__main__":
    unittest.main()
