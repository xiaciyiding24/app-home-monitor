#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app-home-monitor v9.1 升级测试（test_v91.py）

覆盖 v9.1 新增模块：
- scripts/ad_fetcher_enhance.py：广告话术/视频海报/背景图/热度/日期/意图
- scripts/competitor_comparator.py：同类别对比/跨平台对比/相似度/排行榜
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import ad_fetcher_enhance as adfe  # noqa: E402
import competitor_comparator as cc  # noqa: E402


# ============================================================================
# ad_fetcher_enhance 模块测试
# ============================================================================


class TestAdHintKeywordsV2:
    """广告话术关键词扩展测试。"""

    def test_keyword_count_at_least_100(self):
        """扩展版关键词应 ≥100 个（原版 30 个）。"""
        assert len(adfe.AD_HINT_KEYWORDS_V2) >= 100

    def test_is_ad_text_promotional(self):
        """促销类文案应识别为广告。"""
        assert adfe.is_ad_text("限时抢购 立减100") is True

    def test_is_ad_text_new_user(self):
        """拉新类文案应识别为广告。"""
        assert adfe.is_ad_text("新户专享 首购立享") is True

    def test_is_ad_text_normal_text(self):
        """普通文本应识别为非广告。"""
        assert adfe.is_ad_text("今天天气真好") is False

    def test_is_ad_text_empty(self):
        """空文本应返回 False。"""
        assert adfe.is_ad_text("") is False
        assert adfe.is_ad_text(None) is False

    def test_is_ad_text_too_long(self):
        """过长文本（>200 字）应返回 False。"""
        long_text = "限时抢购 " * 100
        assert adfe.is_ad_text(long_text) is False

    def test_is_ad_text_too_short(self):
        """过短文本（<2 字）应返回 False。"""
        assert adfe.is_ad_text("好") is False

    def test_extract_ad_score_counts(self):
        """广告强度分应正确计数。"""
        score = adfe.extract_ad_score("限时抢购 新户专享 立减100 立即申请")
        # 限时 + 抢购 + 新户 + 立减 + 立即 + 申请 = 6
        assert score >= 5

    def test_extract_ad_score_empty(self):
        """空文本得分 0。"""
        assert adfe.extract_ad_score("") == 0

    def test_extract_ad_score_custom_keywords(self):
        """自定义关键词应生效。"""
        score = adfe.extract_ad_score("年度大促 错过等一年", keywords=["年度大促", "错过等一年"])
        assert score == 2


class TestVideoPosterExtraction:
    """视频海报帧提取测试。"""

    def test_video_poster_attribute(self):
        """video[poster] 属性提取。"""
        html = '<video poster="/a.jpg" src="/v.mp4"></video>'
        items = adfe.extract_video_posters_from_html(html)
        assert len(items) == 1
        assert items[0]["poster_url"] == "/a.jpg"

    def test_video_poster_with_title(self):
        """video[poster] 带 title 属性。"""
        html = '<video poster="/a.jpg" title="新手理财课"></video>'
        items = adfe.extract_video_posters_from_html(html)
        assert len(items) == 1
        assert items[0]["poster_url"] == "/a.jpg"
        # title 属性提取（实现允许为 "" 或匹配到的标题）
        assert "title" in items[0]

    def test_video_cover_image(self):
        """video-cover 容器内的 img 应提取。"""
        html = '<div class="video-cover"><img src="/cover.jpg"></div>'
        items = adfe.extract_video_posters_from_html(html)
        assert any(i["poster_url"] == "/cover.jpg" for i in items)

    def test_video_extract_empty(self):
        """无视频元素应返回空。"""
        assert adfe.extract_video_posters_from_html("<div>no video</div>") == []

    def test_video_extract_dedup(self):
        """重复 URL 应去重。"""
        html = '<video poster="/a.jpg"></video><video poster="/a.jpg"></video>'
        items = adfe.extract_video_posters_from_html(html)
        assert len(items) == 1


class TestBackgroundImageExtraction:
    """背景图 CSS 解析测试。"""

    def test_bg_image_url_basic(self):
        """CSS 内 url() 形式。"""
        css = "background-image: url(/img/banner.jpg);"
        urls = adfe.extract_bg_images_from_css(css)
        assert "/img/banner.jpg" in urls

    def test_bg_image_url_with_quotes(self):
        """带引号的 url()。"""
        css = 'background-image: url("/a.jpg");'
        urls = adfe.extract_bg_images_from_css(css)
        assert "/a.jpg" in urls

    def test_bg_image_url_double_quotes(self):
        """双引号 url()。"""
        css = 'background-image: url("/b.jpg");'
        urls = adfe.extract_bg_images_from_css(css)
        assert "/b.jpg" in urls

    def test_bg_image_multiple(self):
        """多条 background-image。"""
        css = """
        .a { background-image: url(/a.jpg); }
        .b { background-image: url(/b.jpg); }
        """
        urls = adfe.extract_bg_images_from_css(css)
        assert "/a.jpg" in urls
        assert "/b.jpg" in urls

    def test_bg_image_filter_data_uri(self):
        """data: URI 应过滤。"""
        css = "background-image: url(data:image/png;base64,iVBOR...)"
        urls = adfe.extract_bg_images_from_css(css)
        assert not any(u.startswith("data:") for u in urls)

    def test_bg_image_filter_keyword(self):
        """关键字 'none'/'inherit' 应过滤。"""
        css = "background: none; background-image: inherit;"
        urls = adfe.extract_bg_images_from_css(css)
        assert "none" not in urls
        assert "inherit" not in urls

    def test_bg_image_from_html_style(self):
        """HTML 内嵌 style 中的 background-image。"""
        html = '<div style="background-image:url(/a.jpg)"><img src="/b.jpg"></div>'
        urls = adfe.extract_bg_images_from_html(html)
        assert "/a.jpg" in urls
        assert "/b.jpg" not in urls  # 仅提取 background-image


class TestHotScoreComputation:
    """热度综合评分测试。"""

    def test_compute_hot_score_default_weights(self):
        """默认权重：点赞×1 + 回复×5 + 浏览×0.1。"""
        score = adfe.compute_hot_score(like_count=10, reply_count=20, view_count=5000)
        # 10*1 + 20*5 + 5000*0.1 = 10 + 100 + 500 = 610
        assert score == 610.0

    def test_compute_hot_score_zero(self):
        """全 0 应得 0。"""
        assert adfe.compute_hot_score(0, 0, 0) == 0.0

    def test_compute_hot_score_custom_weights(self):
        """自定义权重。"""
        score = adfe.compute_hot_score(
            like_count=10, reply_count=20, view_count=5000,
            weight_like=2.0, weight_reply=10.0, weight_view=0.0
        )
        assert score == 220.0

    def test_classify_hot_level_cold(self):
        """< 100 为 cold。"""
        assert adfe.classify_hot_level(50) == "cold"

    def test_classify_hot_level_warm(self):
        """100-10000 为 warm。"""
        assert adfe.classify_hot_level(500) == "warm"

    def test_classify_hot_level_hot(self):
        """10000-100000 为 hot。"""
        assert adfe.classify_hot_level(50000) == "hot"

    def test_classify_hot_level_viral(self):
        """≥100000 为 viral。"""
        assert adfe.classify_hot_level(150000) == "viral"

    def test_classify_hot_level_threshold_boundary(self):
        """边界值：刚好 100 应为 warm。"""
        assert adfe.classify_hot_level(100) == "warm"
        assert adfe.classify_hot_level(10000) == "hot"


class TestDateFlexParsing:
    """日期灵活解析测试。"""

    def test_parse_just_now(self):
        """"刚刚" 应返回当前时间附近。"""
        dt = adfe.parse_date_flex("刚刚")
        assert dt is not None
        delta = abs((datetime.now() - dt).total_seconds())
        assert delta < 5

    def test_parse_minutes_ago(self):
        """"X 分钟前"。"""
        dt = adfe.parse_date_flex("30 分钟前")
        assert dt is not None
        # 应早于当前时间约 30 分钟
        assert (datetime.now() - dt).total_seconds() >= 30 * 60 - 5
        assert (datetime.now() - dt).total_seconds() <= 30 * 60 + 5

    def test_parse_hours_ago(self):
        """"X 小时前"。"""
        dt = adfe.parse_date_flex("3 小时前")
        assert dt is not None
        delta_h = (datetime.now() - dt).total_seconds() / 3600
        assert 2.9 < delta_h < 3.1

    def test_parse_yesterday(self):
        """"昨天"。"""
        dt = adfe.parse_date_flex("昨天")
        expected = datetime.now() - timedelta(days=1)
        # 比较日期
        assert dt.date() == expected.date()

    def test_parse_day_before_yesterday(self):
        """"前天"。"""
        dt = adfe.parse_date_flex("前天")
        expected = datetime.now() - timedelta(days=2)
        assert dt.date() == expected.date()

    def test_parse_days_ago(self):
        """"X 天前"。"""
        dt = adfe.parse_date_flex("5 天前")
        expected_date = (datetime.now() - timedelta(days=5)).date()
        assert dt.date() == expected_date

    def test_parse_iso_date(self):
        """ISO 格式日期。"""
        dt = adfe.parse_date_flex("2026-08-09")
        assert dt.year == 2026 and dt.month == 8 and dt.day == 9

    def test_parse_iso_datetime(self):
        """ISO 格式日期时间。"""
        dt = adfe.parse_date_flex("2026-08-09 15:30:00")
        assert dt.hour == 15 and dt.minute == 30

    def test_parse_chinese_date(self):
        """中文格式 "2026年8月9日"。"""
        dt = adfe.parse_date_flex("2026年8月9日")
        assert dt.year == 2026 and dt.month == 8 and dt.day == 9

    def test_parse_slash_date(self):
        """斜杠格式。"""
        dt = adfe.parse_date_flex("2026/08/09")
        assert dt.year == 2026

    def test_parse_invalid_returns_none(self):
        """无效文本返回 None。"""
        assert adfe.parse_date_flex("not a date") is None
        assert adfe.parse_date_flex("") is None
        assert adfe.parse_date_flex(None) is None

    def test_format_relative_just_now(self):
        """< 60s 应格式化"刚刚"。"""
        result = adfe.format_relative_date(datetime.now())
        assert result == "刚刚"

    def test_format_relative_minutes(self):
        """X 分钟前。"""
        dt = datetime.now() - timedelta(minutes=5)
        assert adfe.format_relative_date(dt) == "5 分钟前"

    def test_format_relative_hours(self):
        """X 小时前。"""
        dt = datetime.now() - timedelta(hours=3)
        assert adfe.format_relative_date(dt) == "3 小时前"

    def test_format_relative_days(self):
        """X 天前。"""
        dt = datetime.now() - timedelta(days=5)
        assert adfe.format_relative_date(dt) == "5 天前"

    def test_format_relative_none_returns_empty(self):
        """None 输入返回空字符串。"""
        assert adfe.format_relative_date(None) == ""


class TestAdIntentClassification:
    """广告意图分类测试。"""

    def test_intent_new_user(self):
        """拉新类广告。"""
        intent, score = adfe.classify_ad_intent("新户专享 立减100")
        assert intent == "拉新"
        assert score >= 2

    def test_intent_activate(self):
        """促活类广告。"""
        intent, score = adfe.classify_ad_intent("立即抢购 限时秒杀")
        assert intent == "促活"

    def test_intent_retain(self):
        """留存类广告。"""
        intent, score = adfe.classify_ad_intent("尊享VIP 私人银行")
        assert intent == "留存"

    def test_intent_other(self):
        """无关键词返回 "其他"。"""
        intent, score = adfe.classify_ad_intent("天气真好")
        assert intent == "其他"
        assert score == 0

    def test_intent_empty(self):
        """空文本。"""
        intent, score = adfe.classify_ad_intent("")
        assert intent == "其他"
        assert score == 0


# ============================================================================
# competitor_comparator 模块测试
# ============================================================================


class TestComputeCompetitorMetric:
    """单竞品指标计算测试。"""

    def test_basic_metric(self):
        """基础指标计算。"""
        from dataclasses import dataclass, field
        from typing import List

        @dataclass
        class FakeFrame:
            ocr_text: str = ""

        @dataclass
        class FakeProduct:
            name: str = ""
            type: str = ""

        @dataclass
        class FakeModule:
            label: str = ""
            kind: str = ""

        @dataclass
        class FakeAd:
            ad_text: str = ""

        @dataclass
        class FakeResult:
            app_key: str = "x"
            app_name: str = "测试APP"
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: List = field(default_factory=list)
            products: List = field(default_factory=list)
            page_modules: List = field(default_factory=list)
            text_ads: List = field(default_factory=list)
            news: List = field(default_factory=list)
            posts: List = field(default_factory=list)

        result = FakeResult(
            carousel_frames=[FakeFrame("限时抢购"), FakeFrame("稳健理财")],
            products=[FakeProduct("基金A"), FakeProduct("基金B"), FakeProduct("保险C")],
            page_modules=[FakeModule("首页", "nav")],
            text_ads=[FakeAd("立即申请")],
        )
        m = cc.compute_metric(result)
        assert m.app_key == "x"
        assert m.carousel_count == 2
        assert m.product_count == 3
        assert m.text_ad_count == 1
        assert m.module_count == 1
        assert m.intensity_score > 0
        # 推广热点：限时抢购 → 节日营销 / 稳健理财 → 稳健理财
        assert len(m.hotsales) >= 1

    def test_intensity_capped_at_100(self):
        """投放强度封顶 100。"""
        from dataclasses import dataclass, field
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        # 大量数据
        @dataclass
        class F:
            ocr_text: str = "限时抢购"
        @dataclass
        class P:
            name: str = "基金A"
        result = FakeResult(
            app_key="x", app_name="测试",
            carousel_frames=[F() for _ in range(100)],
            products=[P() for _ in range(100)],
        )
        m = cc.compute_metric(result)
        assert m.intensity_score <= 100.0


class TestCompareByCategory:
    """同类别对比测试。"""

    def _make_result(self, name, category="基金销售", frames=None, products=None, ads=None):
        from dataclasses import dataclass, field

        @dataclass
        class FakeFrame:
            ocr_text: str = ""
        @dataclass
        class FakeProduct:
            name: str = ""
        @dataclass
        class FakeAd:
            ad_text: str = ""
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = ""
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        r = FakeResult(
            app_key=name,
            app_name=name,
            category=category,
            carousel_frames=[FakeFrame(t) for t in (frames or [])],
            products=[FakeProduct(n) for n in (products or [])],
            text_ads=[FakeAd(t) for t in (ads or [])],
        )
        return r

    def test_compare_two_same_category(self):
        """同一类别 2 家应有 1 个对比报告。"""
        r1 = self._make_result("APP-A", "基金销售", frames=["限时抢购"], products=["基金A"])
        r2 = self._make_result("APP-B", "基金销售", frames=["稳健理财"], products=["基金B"])
        reports = cc.compare_by_category([r1, r2], min_members=2)
        assert len(reports) == 1
        assert reports[0].category == "基金销售"
        assert reports[0].member_count == 2
        assert len(reports[0].metrics) == 2

    def test_compare_skip_single_member_category(self):
        """< min_members 的类别跳过。"""
        r1 = self._make_result("APP-A", "基金销售")
        reports = cc.compare_by_category([r1], min_members=2)
        assert reports == []

    def test_compare_multiple_categories(self):
        """多类别分别出报告。"""
        r1 = self._make_result("A1", "基金销售")
        r2 = self._make_result("A2", "基金销售")
        r3 = self._make_result("B1", "银行")
        r4 = self._make_result("B2", "银行")
        reports = cc.compare_by_category([r1, r2, r3, r4], min_members=2)
        assert len(reports) == 2

    def test_compare_sorted_by_member_count(self):
        """报告按成员数降序。"""
        r1 = self._make_result("A1", "基金销售")
        r2 = self._make_result("A2", "基金销售")
        r3 = self._make_result("A3", "基金销售")
        r4 = self._make_result("B1", "银行")
        r5 = self._make_result("B2", "银行")
        reports = cc.compare_by_category([r1, r2, r3, r4, r5], min_members=2)
        # 基金销售 3 家 vs 银行 2 家 → 基金销售在前
        assert reports[0].category == "基金销售"
        assert reports[1].category == "银行"

    def test_compare_highlights_present(self):
        """报告含要点。"""
        r1 = self._make_result("APP-A", "基金销售", frames=["限时抢购"] * 10)
        r2 = self._make_result("APP-B", "基金销售", frames=["稳健理财"] * 5)
        reports = cc.compare_by_category([r1, r2], min_members=2)
        assert len(reports[0].highlights) >= 1


class TestCompareByPlatform:
    """跨平台对比测试。"""

    def _make(self, name, source_type="app"):
        from dataclasses import dataclass, field

        @dataclass
        class FakeFrame:
            ocr_text: str = ""
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        return FakeResult(
            app_key=name, app_name=name,
            source_type=source_type,
            carousel_frames=[FakeFrame("x")],
        )

    def test_compare_platforms(self):
        """混合平台数据应分组对比。"""
        results = [
            self._make("APP-1", "app"),
            self._make("WEB-1", "website"),
            self._make("MEDIA-1", "media"),
            self._make("FORUM-1", "forum"),
        ]
        reports = cc.compare_by_platform(results)
        platforms = {r.platform for r in reports}
        assert platforms == {"app", "website", "media", "forum"}

    def test_compare_top_source_identified(self):
        """top_source 应被识别。"""
        results = [
            self._make("APP-1", "app"),
            self._make("APP-2", "app"),
        ]
        reports = cc.compare_by_platform(results)
        assert reports[0].top_source in ("APP-1", "APP-2")

    def test_compare_sorted_by_total_items(self):
        """报告按 total_items 降序。"""
        results = [
            self._make("APP-1", "app"),
            self._make("MEDIA-1", "media"),
        ]
        reports = cc.compare_by_platform(results)
        # 应按 total_items 降序
        if len(reports) >= 2:
            assert reports[0].total_items >= reports[1].total_items


class TestCrossPlatformSummary:
    """跨平台汇总测试。"""

    def test_summary_structure(self):
        """汇总报告含必要字段。"""
        results = []
        from dataclasses import dataclass, field
        @dataclass
        class FakeResult:
            app_key: str = "x"
            app_name: str = "测试"
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        results = [FakeResult()]
        summary = cc.cross_platform_summary(results)
        assert "platforms" in summary
        assert "total_sources" in summary
        assert "total_items" in summary
        assert "highlights" in summary

    def test_summary_empty_results(self):
        """空结果返回空汇总。"""
        summary = cc.cross_platform_summary([])
        assert summary["total_sources"] == 0


class TestAdSimilarity:
    """广告语相似度测试。"""

    def test_identical_text_high_similarity(self):
        """相同文本相似度 1.0。"""
        sim = cc.compute_ad_similarity("限时抢购 新户专享", "限时抢购 新户专享")
        assert sim == 1.0

    def test_completely_different(self):
        """完全不同文本相似度 0.0。"""
        sim = cc.compute_ad_similarity("限时抢购", "稳健理财 年化4%")
        assert sim == 0.0

    def test_partial_overlap(self):
        """部分重叠相似度在 0-1 之间。"""
        sim = cc.compute_ad_similarity("限时抢购 新户专享 立减100", "限时抢购 稳健理财 立享50")
        assert 0 < sim < 1

    def test_empty_text_returns_zero(self):
        """空文本相似度 0。"""
        assert cc.compute_ad_similarity("", "新户专享") == 0.0
        assert cc.compute_ad_similarity("限时", "") == 0.0

    def test_jaccard_with_keywords(self):
        """关键词命中应计入 Jaccard。"""
        # 两段都有"新人理财"关键词
        sim = cc.compute_ad_similarity("新人理财 稳健收益", "新客理财 稳健收益")
        # 至少关键词"新人理财"+"稳健收益"算 2 个交集
        assert sim > 0

    def test_compare_similarity_top_n(self):
        """compare_ad_similarity 返回 TOP N。"""
        from dataclasses import dataclass, field
        @dataclass
        class FakeFrame:
            ocr_text: str = ""
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        results = [
            FakeResult(app_key="a", app_name="APP-A", carousel_frames=[FakeFrame("限时抢购 新户专享")]),
            FakeResult(app_key="b", app_name="APP-B", carousel_frames=[FakeFrame("限时抢购 新户专享")]),
            FakeResult(app_key="c", app_name="APP-C", carousel_frames=[FakeFrame("稳健理财 年化4%")]),
        ]
        pairs = cc.compare_ad_similarity(results, top_n=5, min_jaccard=0.2)
        # a-b 相似度最高，应排第一
        assert len(pairs) >= 1
        # TOP1 应该是 a-b
        assert {pairs[0].app_a, pairs[0].app_b} == {"APP-A", "APP-B"}

    def test_compare_similarity_below_threshold(self):
        """低于阈值不返回。"""
        from dataclasses import dataclass, field
        @dataclass
        class FakeFrame:
            ocr_text: str = ""
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        results = [
            FakeResult(app_key="a", app_name="APP-A", carousel_frames=[FakeFrame("限时抢购")]),
            FakeResult(app_key="b", app_name="APP-B", carousel_frames=[FakeFrame("稳健理财")]),
        ]
        pairs = cc.compare_ad_similarity(results, top_n=5, min_jaccard=0.5)
        # a-b 不相似
        assert pairs == []


class TestIntensityLeaderboard:
    """投放强度排行榜测试。"""

    def test_leaderboard_sorted_by_score(self):
        """排行榜按强度降序。"""
        from dataclasses import dataclass, field
        @dataclass
        class FakeFrame:
            ocr_text: str = ""
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        results = [
            FakeResult(app_key="a", app_name="A", carousel_frames=[FakeFrame("x")]),
            FakeResult(app_key="b", app_name="B",
                        carousel_frames=[FakeFrame("x") for _ in range(20)]),
        ]
        leaders = cc.intensity_leaderboard(results, top_n=5)
        assert len(leaders) == 2
        # B 应排第一
        assert leaders[0].app_name == "B"

    def test_leaderboard_top_n(self):
        """top_n 限制返回数量。"""
        from dataclasses import dataclass, field
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        results = [FakeResult(app_key=f"a{i}", app_name=f"A{i}") for i in range(20)]
        leaders = cc.intensity_leaderboard(results, top_n=5)
        assert len(leaders) == 5


class TestFullCompetitorReport:
    """完整竞品分析报告测试。"""

    def test_full_report_structure(self):
        """完整报告含 4 大板块。"""
        from dataclasses import dataclass, field
        @dataclass
        class FakeFrame:
            ocr_text: str = ""
        @dataclass
        class FakeResult:
            app_key: str = ""
            app_name: str = ""
            category: str = "基金销售"
            source_type: str = "app"
            carousel_frames: list = field(default_factory=list)
            products: list = field(default_factory=list)
            page_modules: list = field(default_factory=list)
            text_ads: list = field(default_factory=list)
            news: list = field(default_factory=list)
            posts: list = field(default_factory=list)
        results = [
            FakeResult(app_key="a1", app_name="APP-A", category="基金销售",
                        carousel_frames=[FakeFrame("限时抢购")]),
            FakeResult(app_key="a2", app_name="APP-B", category="基金销售",
                        carousel_frames=[FakeFrame("稳健理财")]),
            FakeResult(app_key="b1", app_name="WEB-1", category="基金销售",
                        source_type="website", carousel_frames=[FakeFrame("x")]),
        ]
        report = cc.full_competitor_report(results)
        assert "by_category" in report
        assert "by_platform" in report
        assert "similarity_pairs" in report
        assert "intensity_leaderboard" in report
        assert "highlights" in report
        # 至少应有一份类别报告
        assert len(report["by_category"]) >= 1
        # 至少 2 个平台
        assert len(report["by_platform"]) >= 2


# ============================================================================
# BUG 修复回归（v9.1 数据准确度）
# ============================================================================


class TestBugFixesV91:
    """v9.1 BUG 修复回归测试。"""

    def test_bug_1_keyword_expansion(self):
        """BUG-001：广告关键词扩展至 100+。"""
        assert len(adfe.AD_HINT_KEYWORDS_V2) >= 100

    def test_bug_2_video_poster_extraction(self):
        """BUG-002：video[poster] 提取（v8 阶段2 部分实装）。"""
        html = '<video poster="/v.jpg" title="理财课"></video>'
        items = adfe.extract_video_posters_from_html(html)
        assert items and items[0]["poster_url"] == "/v.jpg"

    def test_bug_3_bg_image_full_coverage(self):
        """BUG-003：背景图解析覆盖双引号/单引号/无引号。"""
        for css in [
            'background-image: url(/a.jpg);',
            'background-image: url("/a.jpg");',
            "background-image: url('/a.jpg');",
        ]:
            urls = adfe.extract_bg_images_from_css(css)
            assert "/a.jpg" in urls, f"未提取: {css}"

    def test_bug_4_date_relative_parsing(self):
        """BUG-004：相对时间解析（"X 小时前"/"昨天"）。"""
        dt = adfe.parse_date_flex("3 小时前")
        assert dt is not None
        assert abs((datetime.now() - dt).total_seconds() / 3600 - 3) < 0.1

    def test_bug_5_hot_score_formula(self):
        """BUG-005：热度综合评分公式。"""
        # 点赞 × 1 + 回复 × 5 + 浏览 × 0.1
        score = adfe.compute_hot_score(10, 20, 5000)
        assert score == 610.0

    def test_bug_6_ad_intent_4_types(self):
        """BUG-006：广告意图分 4 类（拉新/促活/留存/挽回）。"""
        assert "拉新" in adfe.AD_INTENT_KEYWORDS
        assert "促活" in adfe.AD_INTENT_KEYWORDS
        assert "留存" in adfe.AD_INTENT_KEYWORDS
        assert "挽回" in adfe.AD_INTENT_KEYWORDS


# ============================================================================
# 集成测试
# ============================================================================


class TestIntegrationV91:
    """v9.1 集成测试。"""

    def test_pipeline_enhance_to_compare(self):
        """完整链路：adfe 增强数据 → cc 对比分析。"""
        # 模拟 2 家基金销售类 APP
        texts_a = ["新户专享 立减100", "限时抢购 立即申请", "稳健理财"]
        texts_b = ["新户专享 立享50", "立即抢购 限时秒杀", "年化4%"]

        # 1. adfe 增强：识别广告强度
        score_a = sum(adfe.extract_ad_score(t) for t in texts_a)
        score_b = sum(adfe.extract_ad_score(t) for t in texts_b)
        assert score_a > 0 and score_b > 0

        # 2. cc 对比：相似度
        sim = cc.compute_ad_similarity(" ".join(texts_a), " ".join(texts_b))
        assert sim > 0  # 部分重叠

    def test_pipeline_intent_to_summary(self):
        """广告意图 → 投放强度。"""
        # 拉新类广告越多 → 拉新意图越强
        new_user_text = "新户专享 首购立减 立即申请"
        intent, score = adfe.classify_ad_intent(new_user_text)
        assert intent == "拉新"
        assert score >= 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])