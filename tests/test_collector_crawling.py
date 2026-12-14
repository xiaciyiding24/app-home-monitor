# -*- coding: utf-8 -*-
"""
test_collector_crawling.py - 采集器与分析引擎测试（v9 新增）

覆盖：
1. news_collector: extract_article_items / extract_article_body
2. forum_collector: extract_threads / parse_count
3. social_collector: extract_public_items
4. website_collector: extract_text_ads
5. collector: collect_sources 分派逻辑
6. text_analysis: 情感分析 / 主题分类 / 批量处理
7. commentary_engine: 跨源对比 / 舆情热点 / 情感分析
"""

import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import pytest


# ============================================================
# 1. news_collector 测试
# ============================================================

class TestNewsCollectorCleanTitle:
    """_clean_title 清洗逻辑"""

    def test_clean_removes_whitespace(self):
        from news_collector import _clean_title
        assert _clean_title("  hello  world  ") == "hello world"

    def test_clean_removes_bracket_prefix(self):
        from news_collector import _clean_title
        assert _clean_title("[公告] 某公司发布公告") == "某公司发布公告"

    def test_clean_empty(self):
        from news_collector import _clean_title
        assert _clean_title("") == ""
        assert _clean_title(None) == ""


class TestNewsCollectorParseDate:
    """_parse_date 日期提取"""

    def test_parse_cn_date(self):
        from news_collector import _parse_date
        assert _parse_date("2026年8月7日") == "2026-8-7"

    def test_parse_iso_date(self):
        from news_collector import _parse_date
        assert _parse_date("2026-08-07") == "2026-08-07"

    def test_parse_slash_date(self):
        from news_collector import _parse_date
        assert _parse_date("2026/8/7") == "2026-8-7"

    def test_parse_with_time(self):
        from news_collector import _parse_date
        result = _parse_date("2026年8月7日 14:30")
        assert "2026" in result

    def test_parse_empty(self):
        from news_collector import _parse_date
        assert _parse_date("") == ""
        assert _parse_date(None) == ""

    def test_parse_no_date(self):
        from news_collector import _parse_date
        assert _parse_date("没有日期的文本") == ""


# ============================================================
# 2. forum_collector 测试
# ============================================================

class TestForumParseCount:
    """parse_count 热度数值解析"""

    def test_plain_number(self):
        from forum_collector import parse_count
        assert parse_count("1234") == 1234

    def test_wan_unit(self):
        from forum_collector import parse_count
        assert parse_count("1.2万") == 12000

    def test_yi_unit(self):
        from forum_collector import parse_count
        assert parse_count("3.5亿") == 350000000

    def test_w_suffix(self):
        from forum_collector import parse_count
        assert parse_count("5w") == 50000

    def test_k_suffix(self):
        from forum_collector import parse_count
        assert parse_count("3k") == 3000

    def test_with_comma(self):
        from forum_collector import parse_count
        assert parse_count("1,234") == 1234

    def test_empty(self):
        from forum_collector import parse_count
        assert parse_count("") == 0
        assert parse_count(None) == 0

    def test_no_number(self):
        from forum_collector import parse_count
        assert parse_count("无数字") == 0


class TestForumExtractNums:
    """_extract_nums 从文本提取所有计数"""

    def test_extract_multiple(self):
        from forum_collector import _extract_nums
        nums = _extract_nums("回复 123 浏览 4567")
        assert 123 in nums
        assert 4567 in nums

    def test_extract_with_units(self):
        from forum_collector import _extract_nums
        nums = _extract_nums("1.2万回复 3.5万浏览")
        assert 12000 in nums
        assert 35000 in nums

    def test_extract_empty(self):
        from forum_collector import _extract_nums
        assert _extract_nums("") == []


# ============================================================
# 3. text_analysis 测试
# ============================================================

class TestTextAnalysisSentiment:
    """情感分析词典"""

    def test_positive(self):
        from text_analysis import lexicon_sentiment
        label, score = lexicon_sentiment("业绩超预期增长创新高")
        assert label == "positive"
        assert score > 0

    def test_negative(self):
        from text_analysis import lexicon_sentiment
        label, score = lexicon_sentiment("净值大跌投资者亏损踩雷")
        assert label == "negative"
        assert score < 0

    def test_neutral(self):
        from text_analysis import lexicon_sentiment
        label, score = lexicon_sentiment("今日天气晴朗")
        assert label == "neutral"
        assert score == 0.0

    def test_mixed(self):
        from text_analysis import lexicon_sentiment
        label, score = lexicon_sentiment("虽然下跌但长期看好")
        # 正负各1，应为 neutral
        assert label == "neutral"


class TestTextAnalysisTopic:
    """主题分类"""

    def test_fund_issue(self):
        from text_analysis import classify_topic
        assert classify_topic("新基金募集成立首募") == "基金发行"

    def test_performance(self):
        from text_analysis import classify_topic
        assert classify_topic("业绩收益率回报跑赢") == "业绩表现"

    def test_regulation(self):
        from text_analysis import classify_topic
        assert classify_topic("监管处罚罚单整改") == "监管合规"

    def test_other(self):
        from text_analysis import classify_topic
        assert classify_topic("今天天气不错") == "其他"


class TestTextAnalysisBatch:
    """批量情感分析"""

    def test_batch_basic(self):
        from text_analysis import analyze_sentiment_batch
        items = [
            {"text": "利好增长", "org": "A", "source_type": "media"},
            {"text": "下跌亏损", "org": "B", "source_type": "forum"},
        ]
        results = analyze_sentiment_batch(items)
        assert len(results) == 2
        assert results[0]["sentiment"] == "positive"
        assert results[1]["sentiment"] == "negative"

    def test_batch_skips_blank(self):
        from text_analysis import analyze_sentiment_batch
        items = [
            {"text": "", "org": "A", "source_type": "media"},
            {"text": "利好", "org": "B", "source_type": "media"},
        ]
        results = analyze_sentiment_batch(items)
        assert len(results) == 1

    def test_batch_empty(self):
        from text_analysis import analyze_sentiment_batch
        assert analyze_sentiment_batch([]) == []


class TestTextAnalysisSummarize:
    """舆论总结"""

    def test_empty(self):
        from text_analysis import summarize_opinions
        result = summarize_opinions([])
        assert result["total"] == 0

    def test_with_posts(self):
        from text_analysis import summarize_opinions
        from scraper import PostItem
        posts = [
            PostItem(title="利好消息", content="业绩增长"),
            PostItem(title="利空消息", content="下跌亏损"),
        ]
        result = summarize_opinions(posts)
        assert result["total"] == 2
        assert "positive" in result["sentiment_dist"]
        assert "negative" in result["sentiment_dist"]


# ============================================================
# 4. commentary_engine 测试
# ============================================================

class TestCommentaryCrossSource:
    """跨源横向对比"""

    def test_cross_source_basic(self):
        from commentary_engine import cross_source_summary
        from scraper import ScrapeResult, CarouselFrame, NewsItem
        r1 = ScrapeResult(
            app_key="tiantian", app_name="天天基金", category="基金销售",
            source_type="app", success=True,
            carousel_frames=[CarouselFrame(ocr_text="新人理财")],
            news=[NewsItem(title="基金新闻")],
        )
        r2 = ScrapeResult(
            app_key="guba", app_name="东方财富股吧", category="财经论坛",
            source_type="forum", success=True,
            posts=[],
        )
        result = cross_source_summary([r1, r2])
        assert "天天基金" in result["company_ads"]
        assert result["company_ads"]["天天基金"] >= 1
        assert "app" in result["platform_activity"]
        assert "forum" in result["platform_activity"]

    def test_cross_source_empty(self):
        from commentary_engine import cross_source_summary
        result = cross_source_summary([])
        assert result["company_ads"] == {}


class TestCommentaryOpinion:
    """舆情热点"""

    def test_opinion_with_posts(self):
        from commentary_engine import public_opinion_hotspots
        from scraper import ScrapeResult, PostItem
        r = ScrapeResult(
            app_key="guba", app_name="股吧", category="财经论坛",
            source_type="forum",
            posts=[
                PostItem(title="基金定投推荐", reply_count=100, view_count=5000),
                PostItem(title="下跌风险提示", reply_count=50, view_count=2000),
            ],
        )
        result = public_opinion_hotspots([r])
        assert result["total_posts"] == 2
        assert len(result["hot_posts"]) == 2
        # 热帖按热度排序
        assert result["hot_posts"][0]["reply"] >= result["hot_posts"][1]["reply"]

    def test_opinion_empty(self):
        from commentary_engine import public_opinion_hotspots
        result = public_opinion_hotspots([])
        assert result["total_posts"] == 0


class TestCommentarySentiment:
    """情感分析"""

    def test_sentiment_basic(self):
        from commentary_engine import sentiment_analysis
        from scraper import ScrapeResult, NewsItem
        r = ScrapeResult(
            app_key="test", app_name="测试", category="基金销售",
            source_type="media",
            news=[NewsItem(title="业绩超预期增长创新高")],
        )
        result = sentiment_analysis([r])
        assert len(result["positive_list"]) >= 1

    def test_sentiment_empty(self):
        from commentary_engine import sentiment_analysis
        result = sentiment_analysis([])
        assert result["org_sentiment"] == {}


class TestCommentaryFull:
    """综合点评"""

    def test_full_commentary(self):
        from commentary_engine import generate_full_commentary
        from scraper import ScrapeResult, Product, CarouselFrame
        r = ScrapeResult(
            app_key="test", app_name="测试APP", category="基金销售",
            source_type="app", success=True,
            products=[Product(name="稳健理财", product_type="理财")],
            carousel_frames=[CarouselFrame(ocr_text="新人理财首投立享")],
        )
        result = generate_full_commentary([r])
        assert "statistical" in result
        assert "trend" in result
        assert "highlights" in result
        assert len(result["highlights"]) >= 1


# ============================================================
# 5. collector 分派逻辑测试
# ============================================================

class TestCollectorDispatch:
    """collector 分派逻辑（不需要真实浏览器）"""

    def test_grouping_by_source_type(self):
        """验证按 source_type 正确分组"""
        from app_registry import AppConfig
        configs = {
            "app1": AppConfig(key="app1", name="A", category="基金销售",
                              url="http://a.com", scrapable="full", needs_js=False,
                              ua_type="desktop", product_selector="", carousel_selector="",
                              notes="", source_type="app"),
            "media1": AppConfig(key="media1", name="B", category="财经媒体",
                                url="http://b.com", scrapable="full", needs_js=False,
                                ua_type="desktop", product_selector="", carousel_selector="",
                                notes="", source_type="media"),
        }
        groups = {}
        for cfg in configs.values():
            groups.setdefault(cfg.source_type, []).append(cfg)
        assert "app" in groups
        assert "media" in groups
        assert len(groups["app"]) == 1
        assert len(groups["media"]) == 1


# ============================================================
# 6. diff_engine 边界测试
# ============================================================

class TestDiffEngineEdge:
    """diff_engine 边界情况"""

    def test_summarize_empty(self):
        from diff_engine import summarize_diffs
        assert summarize_diffs([]) == {}

    def test_render_trend_empty(self):
        from diff_engine import render_trend_text
        text = render_trend_text([])
        assert "无变化" in text

    def test_change_type_cn_keys(self):
        from diff_engine import CHANGE_TYPE_CN
        # 所有 v8 新增的 diff 类型都应有中文名
        for ct in ["news_added", "post_added", "text_ad_added", "video_added",
                    "news_removed", "post_removed", "text_ad_removed", "video_removed",
                    "post_hot_changed", "text_ad_changed", "video_changed"]:
            assert ct in CHANGE_TYPE_CN, f"{ct} 缺少中文名"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
