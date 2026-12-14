# -*- coding: utf-8 -*-
"""
test_v105.py - v10.5 专项回归测试（数据获取与分析增强）

覆盖：
1. entity_attribution：别名词典 / 最长优先+区间掩码 / 曝光排行
2. search_collector：search_url 模板填充 / 源筛选 / 空输入安全
3. query_engine v10.5：--keyword 过滤 / 机构曝光 / 热帖榜 / 情感分布 / 按源聚合
4. alert_engine：五规则触发与不触发 / 报告组装排序 / 上期快照
5. storage.get_run_texts：run 文本快照
6. word_exporter 板块 13：_add_alert_section + create_word_report 签名
7. run.py 接线：--search/--keyword 参数与 search_mode 签名

全部离线：真实 sqlite 走临时目录，无网络/无浏览器。
"""

import inspect
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from storage import (RunStorage, NewsRecord, PostRecord, TextAdRecord,
                     FrameRecord)
from entity_attribution import (build_alias_index, attribute_orgs,
                                attribute_counts, org_exposure_ranking,
                                render_exposure_text)
from search_collector import build_search_url, pick_search_sources, SearchCollector
from query_engine import query_range, render_range_report, _match_keyword
from alert_engine import (snapshot_from_results, alert_negative_sentiment,
                          alert_org_negative, alert_hot_post_surge,
                          alert_ad_volume_surge, alert_degraded_sources,
                          build_alert_report, prev_snapshot_from_storage,
                          render_alert_summary)


def _new_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


def _fake_cfg(**kw):
    base = dict(key="src", name="测试源", category="财经媒体",
                url="https://example.com", scrapable="full",
                source_type="media", search_url="", ua_type="desktop")
    base.update(kw)
    return SimpleNamespace(**base)


def _fake_news(title="", summary=""):
    return SimpleNamespace(title=title, summary=summary)


def _fake_post(title="", content="", like=0, reply=0, view=0):
    return SimpleNamespace(title=title, content=content,
                           like_count=like, reply_count=reply, view_count=view)


def _fake_result(news=None, posts=None, frames=0, text_ads=0,
                 success=True, name="测试源"):
    return SimpleNamespace(
        app_key="t", app_name=name, success=success,
        news=news or [], posts=posts or [],
        carousel_frames=[SimpleNamespace()] * frames,
        text_ads=[SimpleNamespace()] * text_ads)


# ============================================================
# 1. 机构实体归因
# ============================================================
class TestEntityAttribution(unittest.TestCase):
    def test_alias_index_builtin(self):
        idx = build_alias_index()
        self.assertEqual(idx["招行"], "招商银行")
        self.assertEqual(idx["招商银行"], "招商银行")
        self.assertEqual(idx["易方达"], "易方达基金")

    def test_alias_index_extra_names(self):
        idx = build_alias_index(extra_names=["某城商行", "招商银行"])
        self.assertEqual(idx["某城商行"], "某城商行")
        # 内置别名优先，extra 不得覆盖
        self.assertEqual(idx["招商银行"], "招商银行")

    def test_attribute_orgs_basic_order(self):
        orgs = attribute_orgs("招商银行发布新品，随后易方达基金跟进")
        self.assertEqual(orgs, ["招商银行", "易方达基金"])

    def test_attribute_orgs_alias_hit(self):
        orgs = attribute_orgs("招行新理财上线，天天基金同步开售")
        self.assertEqual(orgs, ["招商银行", "天天基金"])

    def test_attribute_orgs_dedup(self):
        orgs = attribute_orgs("易方达新发，易方达再出爆款，华夏基金同台")
        self.assertEqual(orgs, ["易方达基金", "华夏基金"])

    def test_attribute_orgs_longest_mask(self):
        # extra 引入短名"招商"不得与"招商银行"区间重叠误计
        orgs = attribute_orgs("招商银行App升级", extra_names=["招商"])
        self.assertEqual(orgs, ["招商银行"])

    def test_attribute_orgs_empty(self):
        self.assertEqual(attribute_orgs(""), [])
        self.assertEqual(attribute_orgs(None), [])
        self.assertEqual(attribute_orgs("今天天气不错"), [])

    def test_attribute_counts(self):
        counts = attribute_counts("招商银行、招行、招商银行的发布会")
        self.assertEqual(counts.get("招商银行"), 3)

    def test_org_exposure_ranking(self):
        items = [
            {"text": "招商银行 新品发布", "title": "招商银行新品"},
            {"text": "招行再发公告", "title": "招行公告"},
            {"text": "易方达基金业绩领跑", "title": "易方达领跑"},
        ]
        ranking = org_exposure_ranking(items, text_fn=lambda x: x["text"],
                                       title_fn=lambda x: x["title"])
        self.assertEqual(ranking[0]["org"], "招商银行")
        self.assertEqual(ranking[0]["count"], 2)
        self.assertTrue(ranking[0]["samples"])
        self.assertEqual(ranking[1]["org"], "易方达基金")

    def test_render_exposure_text(self):
        self.assertIn("未命中", render_exposure_text([]))
        text = render_exposure_text([{"org": "招商银行", "count": 3, "samples": ["样例句"]}])
        self.assertIn("招商银行", text)
        self.assertIn("3 条提及", text)


# ============================================================
# 2. 定向搜索采集器（纯逻辑部分，不起浏览器）
# ============================================================
class TestSearchCollector(unittest.TestCase):
    def test_build_search_url_encodes(self):
        cfg = _fake_cfg(search_url="https://so.example.com/search?q={}")
        url = build_search_url(cfg, "招商银行")
        self.assertEqual(url, "https://so.example.com/search?q=%E6%8B%9B%E5%95%86%E9%93%B6%E8%A1%8C")

    def test_build_search_url_no_template(self):
        self.assertEqual(build_search_url(_fake_cfg(search_url=""), "x"), "")
        self.assertEqual(build_search_url(_fake_cfg(search_url="https://a.com/no_placeholder"), "x"), "")

    def test_pick_search_sources(self):
        cfgs = [
            _fake_cfg(key="m1", source_type="media",
                      search_url="https://m1.com/s?q={}"),
            _fake_cfg(key="f1", source_type="forum",
                      search_url="https://f1.com/s?q={}"),
            _fake_cfg(key="a1", source_type="app",
                      search_url="https://a1.com/s?q={}"),      # 类型不符
            _fake_cfg(key="m2", source_type="media", search_url=""),  # 无模板
        ]
        picked = pick_search_sources(cfgs)
        self.assertEqual([c.key for c in picked], ["m1", "f1"])

    def test_search_sources_empty_keyword(self):
        sc = SearchCollector(headless=True)
        cfgs = [_fake_cfg(search_url="https://m1.com/s?q={}")]
        self.assertEqual(sc.search_sources(cfgs, "  ", "/tmp"), [])

    def test_search_collect_no_targets(self):
        from search_collector import search_collect
        cfgs = [_fake_cfg(source_type="app", search_url="")]
        self.assertEqual(search_collect(cfgs, "招商银行", "/tmp"), [])


# ============================================================
# 3. query_engine v10.5 深度分析（真实临时 sqlite）
# ============================================================
class TestQueryEngineV105(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()
        self.storage = RunStorage(self.db)
        rid = self.storage.insert_run("媒体,论坛", ts="2026-08-20T10:00:00")
        self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="招商银行发布财富新品", summary="招行发力零售",
                       content_hash="h1"),
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="行业观察：基金发行回暖", summary="易方达基金领跑",
                       content_hash="h2"),
        ])
        self.storage.bulk_insert_posts(rid, [
            PostRecord(source_key="xq", source_name="雪球",
                       title="招商银行值得持有吗", content="讨论招行基本面",
                       like_count=100, reply_count=50, view_count=10000,
                       content_hash="p1"),
            PostRecord(source_key="xq", source_name="雪球",
                       title="冷门帖", content="无热度",
                       content_hash="p2"),
        ])
        self.storage.bulk_insert_text_ads(rid, [
            TextAdRecord(source_key="csb", source_name="中国证券报",
                         ad_text="招商银行 新户专享", content_hash="a1"),
        ])
        self.rid = rid

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_match_keyword_basic(self):
        items = [{"title": "ABC 新闻", "summary": ""},
                 {"title": "无关", "summary": "abc 出现在摘要"}]
        self.assertEqual(len(_match_keyword(items, "abc", ["title", "summary"])), 2)
        self.assertEqual(len(_match_keyword(items, "xyz", ["title", "summary"])), 0)
        self.assertEqual(len(_match_keyword(items, "", ["title"])), 2)

    def test_keyword_filters_all_content(self):
        report = query_range(self.storage, keyword="招商银行")
        self.assertEqual(report.keyword, "招商银行")
        self.assertEqual(report.news_count, 1)     # 仅命中 1 篇
        self.assertEqual(report.post_count, 1)
        self.assertEqual(report.text_ad_count, 1)

    def test_keyword_none_keeps_all(self):
        report = query_range(self.storage)
        self.assertEqual(report.news_count, 2)
        self.assertEqual(report.post_count, 2)

    def test_org_exposure_computed(self):
        report = query_range(self.storage)
        orgs = [r["org"] for r in report.org_exposure]
        self.assertIn("招商银行", orgs)
        self.assertIn("易方达基金", orgs)
        # 招商银行被 新闻1+帖子1 提及 = 2 次，排最前
        self.assertEqual(report.org_exposure[0]["org"], "招商银行")
        self.assertEqual(report.org_exposure[0]["count"], 2)

    def test_top_posts_sorted_by_hot(self):
        report = query_range(self.storage)
        self.assertEqual(len(report.top_posts), 2)
        first = report.top_posts[0]
        self.assertEqual(first["title"], "招商银行值得持有吗")
        self.assertGreater(first["hot_score"], report.top_posts[1]["hot_score"])
        self.assertTrue(first["hot_level"])

    def test_sentiment_dist_total(self):
        report = query_range(self.storage)
        total = sum(report.sentiment_dist.values())
        self.assertEqual(total, report.news_count + report.post_count)

    def test_source_agg(self):
        report = query_range(self.storage)
        by_key = {s["source_key"]: s for s in report.source_agg}
        self.assertEqual(by_key["csb"]["news"], 2)
        self.assertEqual(by_key["csb"]["text_ads"], 1)
        self.assertEqual(by_key["xq"]["posts"], 2)

    def test_render_contains_new_sections(self):
        report = query_range(self.storage, keyword="招商银行")
        text = render_range_report(report)
        self.assertIn("关键词：招商银行", text)
        self.assertIn("机构曝光度排行", text)
        self.assertIn("热帖榜", text)
        self.assertIn("舆情情感分布", text)
        self.assertIn("按数据源聚合", text)


# ============================================================
# 4. 舆情异动预警引擎
# ============================================================
class TestAlertEngine(unittest.TestCase):
    def test_snapshot_from_results(self):
        r = _fake_result(
            news=[_fake_news("标题", "摘要")],
            posts=[_fake_post("帖", "正文", like=1, reply=2, view=3)],
            frames=2, text_ads=3)
        snap = snapshot_from_results([r])
        self.assertEqual(snap["news_texts"], ["标题 摘要"])
        self.assertEqual(snap["post_texts"], ["帖 正文"])
        self.assertEqual(snap["post_hot"], [(1, 2, 3)])
        self.assertEqual(snap["ad_count"], 5)

    def test_negative_sentiment_fire(self):
        texts = ["暴跌来袭", "基金巨亏", "监管处罚落地", "踩雷违约",
                 "市场崩盘", "净值回撤"]
        alert = alert_negative_sentiment(texts)
        self.assertIsNotNone(alert)
        self.assertEqual(alert["level"], "high")
        self.assertEqual(alert["rule"], "negative_sentiment")

    def test_negative_sentiment_not_fire_small_sample(self):
        self.assertIsNone(alert_negative_sentiment(["暴跌", "巨亏"]))

    def test_negative_sentiment_not_fire_low_ratio(self):
        texts = ["暴跌来袭", "市场平稳运行", "新品发布", "行业交流",
                 "数据发布", "会议召开"]
        self.assertIsNone(alert_negative_sentiment(texts))

    def test_org_negative_fire(self):
        texts = ["招商银行 暴跌", "招商银行 被罚", "招商银行 巨亏",
                 "招商银行 业绩利好"]
        alerts = alert_org_negative(texts)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["level"], "medium")
        self.assertIn("招商银行", alerts[0]["title"])

    def test_org_negative_not_fire_few_mentions(self):
        alerts = alert_org_negative(["招商银行 暴跌", "招商银行 被罚"])
        self.assertEqual(alerts, [])

    def test_hot_post_surge_fire(self):
        prev = [(0, 0, 100)]             # avg = 10
        cur = [(0, 0, 1000)]             # avg = 100 → 10 倍
        alert = alert_hot_post_surge(cur, prev)
        self.assertIsNotNone(alert)
        self.assertEqual(alert["level"], "medium")

    def test_hot_post_surge_skip(self):
        self.assertIsNone(alert_hot_post_surge([(0, 0, 1000)], None))
        self.assertIsNone(alert_hot_post_surge([(0, 0, 1000)], []))
        self.assertIsNone(alert_hot_post_surge([(0, 0, 100)], [(0, 0, 100)]))

    def test_ad_volume_surge(self):
        alert = alert_ad_volume_surge(20, 10)
        self.assertIsNotNone(alert)
        self.assertEqual(alert["level"], "low")
        self.assertIsNone(alert_ad_volume_surge(12, 10))   # 1.2 < 1.5
        self.assertIsNone(alert_ad_volume_surge(20, 0))
        self.assertIsNone(alert_ad_volume_surge(20, None))

    def test_degraded_sources(self):
        self.assertIsNone(alert_degraded_sources([_fake_result(success=True)]))
        alert = alert_degraded_sources([_fake_result(success=True),
                                        _fake_result(success=False)])
        self.assertEqual(alert["level"], "low")
        alert = alert_degraded_sources([_fake_result(success=False),
                                        _fake_result(success=False)])
        self.assertEqual(alert["level"], "high")

    def test_build_alert_report_sorted(self):
        results = [
            _fake_result(news=[_fake_news("暴跌", "巨亏")] * 6, success=True),
            _fake_result(success=False),
        ]
        report = build_alert_report(results)
        levels = [a["level"] for a in report["alerts"]]
        self.assertEqual(levels, sorted(
            levels, key=lambda x: {"high": 0, "medium": 1, "low": 2}[x]))
        self.assertGreaterEqual(report["counts"]["high"], 1)
        self.assertFalse(report["has_prev"])
        self.assertEqual(report["stats"]["news_count"], 6)

    def test_build_alert_report_with_prev(self):
        cur = [_fake_result(posts=[_fake_post("热帖", "内容", view=10000)])]
        prev = {"news_texts": [], "post_texts": ["旧帖"],
                "post_hot": [(0, 0, 100)], "ad_count": 1}
        report = build_alert_report(cur, prev_snapshot=prev)
        self.assertTrue(report["has_prev"])
        rules = [a["rule"] for a in report["alerts"]]
        self.assertIn("hot_post_surge", rules)

    def test_prev_snapshot_from_storage(self):
        db = _new_db()
        try:
            storage = RunStorage(db)
            r1 = storage.insert_run("一期", ts="2026-08-01T10:00:00")
            storage.bulk_insert_news(r1, [
                NewsRecord(source_key="m", source_name="媒体",
                           title="上期新闻", content_hash="n1")])
            r2 = storage.insert_run("二期", ts="2026-08-02T10:00:00")
            snap = prev_snapshot_from_storage(storage, exclude_run_id=r2)
            self.assertEqual(snap["news_texts"], ["上期新闻"])
            storage.close()
        finally:
            try:
                os.unlink(db)
            except OSError:
                pass

    def test_render_alert_summary(self):
        text = render_alert_summary({"alerts": [], "counts": {}, "has_prev": False})
        self.assertIn("未触发", text)
        report = build_alert_report([_fake_result(success=False)])
        text = render_alert_summary(report)
        self.assertIn("采集降级源", text)


# ============================================================
# 5. storage.get_run_texts
# ============================================================
class TestStorageRunTexts(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()
        self.storage = RunStorage(self.db)

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_get_run_texts(self):
        rid = self.storage.insert_run("测试")
        self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="m", source_name="媒体",
                       title="新闻标题", summary="摘要", content_hash="n1")])
        self.storage.bulk_insert_posts(rid, [
            PostRecord(source_key="f", source_name="论坛",
                       title="帖子", content="正文",
                       like_count=3, reply_count=2, view_count=100,
                       content_hash="p1")])
        self.storage.bulk_insert_text_ads(rid, [
            TextAdRecord(source_key="m", source_name="媒体",
                         ad_text="广告文案", content_hash="a1")])
        self.storage.insert_frame(rid, FrameRecord(
            app_key="app1", app_name="某APP", frame_index=1,
            image_path="", ocr_text="帧文字"))
        snap = self.storage.get_run_texts(rid)
        self.assertEqual(snap["news_texts"], ["新闻标题 摘要"])
        self.assertEqual(snap["post_texts"], ["帖子 正文"])
        self.assertEqual(snap["post_hot"], [(3, 2, 100)])
        self.assertEqual(snap["ad_count"], 2)   # 1 帧 + 1 文字广告

    def test_get_run_texts_empty(self):
        rid = self.storage.insert_run("空")
        snap = self.storage.get_run_texts(rid)
        self.assertEqual(snap["news_texts"], [])
        self.assertEqual(snap["ad_count"], 0)


# ============================================================
# 6. Word 板块 13
# ============================================================
class TestWordAlertSection(unittest.TestCase):
    def test_create_word_report_signature(self):
        from word_exporter import create_word_report
        params = inspect.signature(create_word_report).parameters
        self.assertIn("alert_report", params)
        self.assertIsNone(params["alert_report"].default)

    def _paragraph_texts(self, doc):
        return [p.text for p in doc.paragraphs]

    def test_section_skip_none(self):
        from docx import Document
        from word_exporter import _add_alert_section
        doc = Document()
        _add_alert_section(doc, None, "微软雅黑")
        self.assertFalse(any("舆情异动预警" in t for t in self._paragraph_texts(doc)))

    def test_section_renders_alerts(self):
        from docx import Document
        from word_exporter import _add_alert_section
        doc = Document()
        report = {
            "alerts": [{"rule": "negative_sentiment", "level": "high",
                        "title": "负面舆情占比偏高", "detail": "样本 6 条"}],
            "counts": {"high": 1, "medium": 0, "low": 0},
            "has_prev": True,
            "stats": {"news_count": 6, "post_count": 2, "ad_count": 3},
        }
        _add_alert_section(doc, report, "微软雅黑")
        texts = self._paragraph_texts(doc)
        self.assertTrue(any("十三、舆情异动预警" in t for t in texts))
        self.assertTrue(any("共触发 1 条" in t for t in texts))

    def test_section_calm_with_prev(self):
        from docx import Document
        from word_exporter import _add_alert_section
        doc = Document()
        report = {"alerts": [], "counts": {"high": 0, "medium": 0, "low": 0},
                  "has_prev": True, "stats": {}}
        _add_alert_section(doc, report, "微软雅黑")
        texts = self._paragraph_texts(doc)
        self.assertTrue(any("平稳" in t for t in texts))


# ============================================================
# 7. run.py 接线
# ============================================================
class TestRunWiring(unittest.TestCase):
    def test_cli_source_has_new_flags(self):
        import run
        src = inspect.getsource(run.main)
        self.assertIn("--search", src)
        self.assertIn("--keyword", src)
        self.assertIn("keyword=args.keyword", src)

    def test_search_mode_signature(self):
        import run
        self.assertTrue(callable(getattr(run, "search_mode", None)))
        params = inspect.signature(run.search_mode).parameters
        for name in ("keyword", "headless", "db_path", "proxy"):
            self.assertIn(name, params)

    def test_collect_and_single_mode_pass_alert(self):
        import run
        self.assertIn("alert_report=alert_report",
                      inspect.getsource(run.run_scrape_and_export))
        self.assertIn("alert_report=alert_report",
                      inspect.getsource(run.collect_mode))


if __name__ == "__main__":
    unittest.main()
